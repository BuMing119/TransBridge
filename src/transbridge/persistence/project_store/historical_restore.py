# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Restore a named snapshot whose source revisions or registrations differ from the current project."""

from __future__ import annotations

from dataclasses import replace
import json
import logging
from uuid import uuid4

from transbridge.application.contracts import OperationResult
from transbridge.application.io.identity import EntryRevision
from transbridge.application.projects.models import LifecycleSnapshot
from transbridge.application.projects.nexus_binding import reconcile_nexus_sources
from transbridge.application.projects.provisioning import translation_registry
from transbridge.application.projects.snapshots import SnapshotAdvice, SnapshotPrerequisite
from transbridge.application.projects.source_content import authoritative_baseline_sources, source_content_identity
from transbridge.application.projects.source_input_publication import publish_source_baselines
from transbridge.application.projects.source_registry import SourceRegistrySnapshot
from transbridge.application.projects.storage_contracts import ProjectReadToken
from transbridge.config.text_encoding import (
    DEFAULT_TEXT_ENCODING,
    TEXT_INPUT_ENCODING,
    TEXT_OUTPUT_ENCODING,
)
from transbridge.persistence.v2.ids import VariantId, VariantRef
from transbridge.persistence.v2.models import ProjectDto
from transbridge.persistence.v2.variant import VariantEntryState, VariantSnapshot

from .connection import project_connection
from .encoding_restore import encoding_restore_entries, rekey_states
from .format import ProjectStorageConflict
from .history import snapshot_record, write_snapshot
from .lifecycle import _verify_project, _write_project
from .reads import require_variant
from .records import read_baselines, read_project, read_variant
from .source_updates import ProjectSourceRevisionStore
from .variant_rows import write_variant

_logger = logging.getLogger(__name__)


def _registry(settings: dict) -> SourceRegistrySnapshot:
    """Compare and restore canonical registrations independently of current file references."""
    return translation_registry(SourceRegistrySnapshot.from_project_data(settings))


def _restore_registry(captured: dict, historical: VariantSnapshot) -> dict:
    registry = _registry(captured)
    settings = registry.to_project_data()
    baselines = authoritative_baseline_sources(tuple(settings["sources"]), tuple(settings["source_relations"]))
    # Legacy readers infer pairs from a shared namespace. Persisting a fold needs the recorded relation.
    folded = {item.from_source_id for item in registry.relations if item.folded_into_baseline}
    if {item.source_id for item in registry.sources} - {item["source_id"] for item in baselines} != folded:
        raise SnapshotPrerequisite(SnapshotAdvice.MISMATCHED_RELATIONS)
    registered = {source_content_identity(item): item.get("fingerprint") for item in baselines}
    expected = {item.namespace.value: item.sha256 for item in historical.source_fingerprints}
    if len(baselines) != len(expected) or registered != expected:
        raise SnapshotPrerequisite(SnapshotAdvice.INCOMPLETE_REGISTRY)
    return settings


def _source_revisions_differ(connection, identity: str) -> bool:
    current = tuple(row[0] for row in connection.execute("SELECT source_id FROM project_source ORDER BY ordinal"))
    historical = tuple(
        row[0]
        for row in connection.execute(
            "SELECT source_id FROM snapshot_source WHERE snapshot_id = ? ORDER BY ordinal", (identity,)
        )
    )
    return current != historical


def _restored_source_ids(connection, identity: str, settings: dict) -> tuple[str, ...]:
    # Distinct SQLite revisions may have identical plugin bytes but different localized Strings.
    replaced = {
        row[0]
        for row in connection.execute(
            """
            SELECT s.namespace FROM snapshot_source AS ss JOIN source AS s ON s.id = ss.source_id
            WHERE ss.snapshot_id = ? AND ss.source_id NOT IN (SELECT source_id FROM project_source)
            """,
            (identity,),
        )
    }
    return tuple(source["source_id"] for source in settings["sources"] if source_content_identity(source) in replaced)


class HistoricalSourceRestore:
    def __init__(self, projects, lifecycle, baselines) -> None:
        self.projects = projects
        self.lifecycle = lifecycle
        self.baselines = baselines

    def required(self, identity: str, ref: VariantRef) -> bool:
        with project_connection(self.projects.store_for(ref.project_id).path) as connection:
            snapshot = snapshot_record(connection, identity, ref)
            if _source_revisions_differ(connection, identity):
                return True
            # A folded import has a registration and relation but shares its primary's source revision.
            settings = json.loads(snapshot["source_settings"])
            if settings.keys().isdisjoint({"sources", "source_relations", "source_registry_diagnostics"}):
                return False
            saved = json.loads(connection.execute("SELECT settings FROM project").fetchone()[0])
            return _registry(settings) != _registry(saved)

    def restore(self, identity: str, active, historical: VariantSnapshot, context) -> OperationResult:
        if active.dirty:
            raise SnapshotPrerequisite(SnapshotAdvice.SAVE_CHANGES)
        ref = active.project_ref
        path = self.projects.store_for(ref.identity).path
        with project_connection(path) as connection:
            saved = read_project(connection, ref)
            if saved.envelope.revision != active.persisted_project_revision:
                raise ProjectStorageConflict("project changed before restoring the snapshot")
            row = snapshot_record(connection, identity, historical.ref)
            captured = json.loads(row["source_settings"])
            settings = _restore_registry(captured, historical)
            # Only old re-decoding snapshots restore the codec pair together with physical source revisions.
            legacy_encoding_settings = TEXT_OUTPUT_ENCODING in captured and _source_revisions_differ(
                connection, identity
            )
            if legacy_encoding_settings:
                settings[TEXT_INPUT_ENCODING] = captured.get(TEXT_INPUT_ENCODING, DEFAULT_TEXT_ENCODING)
                settings[TEXT_OUTPUT_ENCODING] = captured[TEXT_OUTPUT_ENCODING]
            data = reconcile_nexus_sources(
                {**saved.envelope.data, **settings},
                changed_source_ids=_restored_source_ids(connection, identity, settings),
            )
            variants = tuple(
                read_variant(connection, VariantRef(VariantId(value), ref.identity))
                for value in saved.envelope.data["variant_ids"]
            )
            _, rows = next((item, rows) for item, rows in variants if item.ref == historical.ref)
            remapped, changed = encoding_restore_entries(connection, identity, rows)
        project = ProjectDto(replace(saved.envelope, revision=saved.envelope.revision + 1, data=data))
        old_variants = tuple(item for item, _ in variants)
        restored = {item.ref: _restore_variant(item, historical, remapped, changed) for item in old_variants}
        target = restored[historical.ref]
        active_revision = next(item.revision for item in old_variants if item.ref == historical.ref)
        transaction_id = uuid4().hex
        diagnostics = []

        def publish():
            def write(connection):
                _verify_project(connection, project, saved.envelope.revision)
                snapshot_record(connection, identity, historical.ref)
                for index, old in enumerate(old_variants):
                    if require_variant(connection, old.ref.identity)["revision"] != old.revision:
                        raise ProjectStorageConflict("a Variant changed before restoring the snapshot")
                    write_snapshot(
                        connection,
                        LifecycleSnapshot(ref, old.ref, old, "恢复快照前"),
                        f"{transaction_id}-{index}",
                        legacy_encoding_settings=legacy_encoding_settings,
                    )
                connection.execute("DELETE FROM project_source")
                connection.execute(
                    """
                    INSERT INTO project_source (source_id, namespace, ordinal)
                    SELECT ss.source_id, s.namespace, ss.ordinal FROM snapshot_source AS ss
                    JOIN source AS s ON s.id = ss.source_id WHERE ss.snapshot_id = ?
                    """,
                    (identity,),
                )
                connection.execute("""
                    DELETE FROM entry_state WHERE entry_id IN (
                        SELECT e.id FROM source_entry AS e
                        WHERE e.source_id NOT IN (SELECT source_id FROM project_source)
                    )
                """)
                _write_project(connection, project)
                for old in old_variants:
                    version = restored[old.ref]
                    write_variant(connection, version, version.entries, old.revision)
                return read_baselines(connection)

            baselines = ()
            try:
                with project_connection(path, write=True) as connection:
                    baselines = write(connection)
            except Exception:
                store = ProjectSourceRevisionStore(self.projects)
                if store.committed_backup(project, tuple(restored.values()), transaction_id) is None:
                    raise
                _logger.warning("Recovered a committed historical source restore from its backup", exc_info=True)
            diagnostics.extend(
                publish_source_baselines(self.baselines, ref, tuple(restored), baselines, allow_empty=True)
            )

        result = self.lifecycle.commit_active_content(
            project,
            target,
            context,
            expected_project_revision=active.project.envelope.revision,
            expected_variant_revision=active_revision,
            before_publish=publish,
            persisted=True,
        )
        if not result.is_success:
            return result
        token = ProjectReadToken(ref.identity, target.ref.identity, project.envelope.revision, target.revision)
        return replace(
            result,
            value={**result.value, "source_read_token": token},
            diagnostics=(*result.diagnostics, *diagnostics),
        )


def _restore_variant(current: VariantSnapshot, historical: VariantSnapshot, remapped, changed) -> VariantSnapshot:
    states = []
    is_target = current.ref == historical.ref
    current_by_key = {
        item.entry_key: item for item in rekey_states(current.entries, remapped, changed, mark_review=not is_target)
    }
    for saved in historical.entries:
        now = current_by_key.get(saved.entry_key, VariantEntryState(saved.entry_key))
        if is_target:
            state = replace(saved, revision=EntryRevision(max(now.revision.value, saved.revision.value) + 1))
        else:
            state = now
        states.append(state)
    return VariantSnapshot(
        current.ref,
        historical.source_fingerprints,
        tuple(states),
        current.revision + 1,
        historical.label_library if is_target else current.label_library,
    )
