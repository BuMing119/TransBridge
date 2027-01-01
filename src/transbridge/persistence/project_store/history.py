# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Named project snapshots over immutable source revisions."""

from __future__ import annotations

from itertools import batched
import json
import sqlite3

from transbridge.application.contracts import DomainError, ErrorCategory
from transbridge.application.projects.models import LifecycleSnapshot
from transbridge.application.projects.snapshots import ProjectSnapshotInfo, SnapshotAdvice, SnapshotPrerequisite
from transbridge.config.text_encoding import TEXT_INPUT_ENCODING, TEXT_OUTPUT_ENCODING
from transbridge.persistence.v2.ids import VariantRef
from transbridge.persistence.v2.variant import SourceFingerprint, VariantSnapshot

from .connection import project_connection
from .entry_codec import STATE_FIELDS, decode_entry, encode_json, pack_text, state_values, unpack_text
from .format import ProjectStoreError
from .reads import entry_lookup
from .records import WorkspaceProjects


class _IncompleteSnapshot(SnapshotPrerequisite, ProjectStoreError):
    """Keep the storage error contract for direct page readers."""


class ProjectHistory:
    def __init__(self, projects: WorkspaceProjects) -> None:
        self.projects = projects

    def list(self, ref: VariantRef) -> tuple[ProjectSnapshotInfo, ...]:
        with project_connection(self.projects.store_for(ref.project_id).path) as connection:
            rows = connection.execute(
                """
                SELECT identity, name, revision FROM named_snapshot
                WHERE variant_id = ? ORDER BY revision DESC, name DESC, identity DESC
                """,
                (ref.identity.value,),
            )
            return tuple(
                ProjectSnapshotInfo(row["identity"], unpack_text(row["name"]), row["revision"]) for row in rows
            )

    def load(self, identity: str, ref: VariantRef) -> VariantSnapshot:
        with project_connection(self.projects.store_for(ref.project_id).path) as connection:
            return load_snapshot(connection, identity, ref)

    def read_page(self, identity: str, ref: VariantRef, *, offset: int = 0, limit: int = 100):
        if offset < 0 or not 1 <= limit <= 1000:
            raise ValueError("historical pages require a non-negative offset and 1–1000 entries")
        with project_connection(self.projects.store_for(ref.project_id).path) as connection:
            snapshot_record(connection, identity, ref)
            return tuple(decode_entry(row) for row in snapshot_entry_rows(connection, identity, limit, offset))

    def delete(self, identity: str, ref: VariantRef) -> None:
        with project_connection(self.projects.store_for(ref.project_id).path, write=True) as connection:
            deleted = connection.execute(
                "DELETE FROM named_snapshot WHERE identity = ? AND variant_id = ?", (identity, ref.identity.value)
            )
            if deleted.rowcount != 1:
                raise ProjectStoreError("snapshot does not belong to this Variant")
            connection.execute("""
                DELETE FROM source WHERE id NOT IN (SELECT source_id FROM project_source)
                    AND id NOT IN (SELECT source_id FROM snapshot_source)
            """)


def write_snapshot(
    connection: sqlite3.Connection,
    snapshot: LifecycleSnapshot,
    identity: str,
    *,
    legacy_encoding_settings: bool = False,
) -> None:
    project = connection.execute("SELECT revision, settings FROM project").fetchone()
    if snapshot.expected_project_revision is not None and snapshot.expected_project_revision != project["revision"]:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "SNAPSHOT_PROJECT_CHANGED",
            "工程已在其他位置更改，请重新打开工程后再创建快照。",
        )
    sources = connection.execute("""
        SELECT ps.namespace, s.namespace, s.fingerprint
        FROM project_source AS ps JOIN source AS s ON s.id = ps.source_id
    """).fetchall()
    expected = {item.namespace.value: item.sha256 for item in snapshot.variant.source_fingerprints}
    if len(sources) != len(expected) or any(
        namespace != stored or expected.get(namespace) != fingerprint for namespace, stored, fingerprint in sources
    ):
        raise _source_mismatch()
    settings = json.loads(project["settings"])
    source_keys = ("sources", "source_relations", "source_registry_diagnostics")
    if legacy_encoding_settings:
        source_keys += (TEXT_INPUT_ENCODING, TEXT_OUTPUT_ENCODING)
    source_settings = {key: settings[key] for key in source_keys if key in settings}
    connection.execute(
        "INSERT INTO named_snapshot VALUES (?, ?, ?, ?, ?, ?)",
        (
            identity,
            snapshot.formal_variant_ref.identity.value,
            pack_text(snapshot.name),
            snapshot.variant.revision,
            encode_json(snapshot.variant.label_library_data()),
            encode_json(source_settings),
        ),
    )
    connection.execute("INSERT INTO snapshot_source SELECT ?, source_id, ordinal FROM project_source", (identity,))
    _write_snapshot_entries(connection, identity, snapshot.variant)


def _source_mismatch() -> DomainError:
    return DomainError(
        ErrorCategory.CONFLICT,
        "SNAPSHOT_SOURCE_MISMATCH",
        "工作副本与已保存的工程来源不一致，请先保存来源变更，再创建快照。",
    )


def _write_snapshot_entries(connection: sqlite3.Connection, identity: str, variant: VariantSnapshot) -> None:
    # Include tombstones and rows outside the workbench preview. Each full entry key must match exactly once.
    expected = connection.execute("""
        SELECT COUNT(*) FROM source_entry WHERE source_id IN (SELECT source_id FROM project_source)
    """).fetchone()[0]
    written = 0
    for batch in batched(variant.entries, 64):
        values = ",".join("(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)" for _ in batch)
        parameters = tuple(value for state in batch for value in (*entry_lookup(state.entry_key), *state_values(state)))
        inserted = connection.execute(
            f"""
            INSERT INTO snapshot_entry_state (snapshot_id, entry_id, {STATE_FIELDS})
            WITH incoming(namespace, local_key, has_original, original, {STATE_FIELDS}) AS (VALUES {values})
            SELECT ?, e.id, {STATE_FIELDS} FROM incoming AS i
            JOIN project_source AS ps ON ps.namespace = i.namespace
            JOIN source_entry AS e ON e.source_id = ps.source_id AND e.local_key = i.local_key
                AND e.has_identity_original = i.has_original AND e.identity_original = i.original
            """,
            (*parameters, identity),
        )
        if inserted.rowcount != len(batch):
            raise _source_mismatch()
        written += inserted.rowcount
    if written != expected:
        raise _source_mismatch()


def snapshot_record(connection: sqlite3.Connection, identity: str, ref: VariantRef) -> sqlite3.Row:
    snapshot = connection.execute(
        "SELECT * FROM named_snapshot WHERE identity = ? AND variant_id = ?", (identity, ref.identity.value)
    ).fetchone()
    if snapshot is None:
        raise ProjectStoreError("snapshot does not belong to this Variant")
    return snapshot


def snapshot_entry_rows(connection: sqlite3.Connection, identity: str, limit: int, offset: int):
    rows = connection.execute(
        """
        SELECT s.namespace, e.*, vs.* FROM snapshot_source AS ss
        JOIN source AS s ON s.id = ss.source_id
        JOIN source_entry AS e ON e.source_id = ss.source_id
        LEFT JOIN snapshot_entry_state AS vs ON vs.snapshot_id = ss.snapshot_id AND vs.entry_id = e.id
        WHERE ss.snapshot_id = ?
        ORDER BY ss.ordinal, e.ordinal LIMIT ? OFFSET ?
        """,
        (identity, limit, offset),
    )
    for row in rows:
        # A named snapshot always has a state even for an explicitly empty translation.
        if row["entry_id"] is None:
            raise _IncompleteSnapshot(SnapshotAdvice.INCOMPLETE_STATES)
        yield row


def load_snapshot(connection: sqlite3.Connection, identity: str, ref: VariantRef) -> VariantSnapshot:
    snapshot = snapshot_record(connection, identity, ref)
    entries = tuple(decode_entry(row).state for row in snapshot_entry_rows(connection, identity, -1, 0))
    state_count = connection.execute(
        "SELECT COUNT(*) FROM snapshot_entry_state WHERE snapshot_id = ?", (identity,)
    ).fetchone()[0]
    if len(entries) != state_count:
        raise _IncompleteSnapshot(SnapshotAdvice.INCOMPLETE_REFERENCES)
    sources = connection.execute(
        """
        SELECT s.namespace, s.fingerprint FROM snapshot_source AS ss JOIN source AS s ON s.id = ss.source_id
        WHERE ss.snapshot_id = ? ORDER BY ss.ordinal
        """,
        (identity,),
    )
    return VariantSnapshot(
        ref,
        tuple(
            SourceFingerprint.from_dict({"namespace": row["namespace"], "sha256": row["fingerprint"]})
            for row in sources
        ),
        entries,
        snapshot["revision"],
        tuple(json.loads(snapshot["label_library"]).items()),
    )
