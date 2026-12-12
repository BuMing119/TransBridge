# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Named snapshots must bind a complete working copy to its own source revisions."""

from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

import pytest

from tests.application.projects import test_source_update, test_source_update_plugin
from tests.application.projects.test_source_update import _xml
from tests.application.projects.test_source_update_plugin import _create, _plugin, _preview, _strings
from transbridge.application.contracts import RequestContext
from transbridge.application.io import FormatId
from transbridge.application.projects import ProjectProvisioningRequest, ProjectSourceRequest
from transbridge.application.projects.remote_binding import ParaTranzProjectBinding
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.config.text_encoding import TEXT_INPUT_ENCODING, TEXT_OUTPUT_ENCODING
from transbridge.persistence.project_store import historical_restore
from transbridge.persistence.project_store.connection import project_connection
from transbridge.persistence.project_store.format import ProjectStoreError
from transbridge.persistence.project_store.history import ProjectHistory
from transbridge.persistence.v2 import VariantChangeSet
from transbridge.persistence.v2.deferred_variant_rows import DeferredVariantRows

project = test_source_update.project
services = test_source_update_plugin.services


def _ok(result):
    assert result.is_success, result.diagnostics
    return result.value


def _assert_rejected(services, context, path):
    lifecycle = services.project_lifecycle
    active = lifecycle.active
    before = active.variant.snapshot()
    generation = lifecycle.generation
    history = services.project_snapshots.list(context)
    persisted = Path(path).read_bytes()

    failed = services.gui_project_commands.save_snapshot("不能混用来源", context)

    assert not failed.is_success
    assert "先保存" in failed.diagnostics[0].message and "来源" in failed.diagnostics[0].message
    assert lifecycle.active is active and active.dirty
    assert active.variant.snapshot() == before and lifecycle.generation == generation
    assert services.project_snapshots.list(context) == history
    assert Path(path).read_bytes() == persisted


@pytest.mark.parametrize("rename", [False, True])
def test_removal_requires_save_then_both_complete_snapshots_restore(project, rename):
    services, _, context, _, path, source_id = project
    commands = services.gui_project_commands
    history = services.project_snapshots
    first = services.project_lifecycle.active.variant.snapshot().entries[0]
    _ok(commands.update_entry(first.entry_key, context, translation="未保存", stage=3))
    _ok(commands.save_snapshot("移除前", context))
    assert services.project_lifecycle.active.dirty
    (original,) = history.list(context)

    _ok(commands.remove_source(source_id, context))
    if rename:
        _ok(services.project_management.rename("Renamed", context))
    _assert_rejected(services, context, path)

    _ok(commands.save(context))
    _ok(commands.save_snapshot("移除后", context))
    empty = next(item for item in history.list(context) if item.name == "移除后")
    _ok(history.restore(original.identity, context))
    reopened = _ok(services.current_project_opener.prepare_active(context)).records.active
    assert [row["source_id"] for row in reopened.project.envelope.data["sources"]] == [source_id]
    assert [(row.translation, row.stage.value) for row in reopened.variant.snapshot().entries] == [
        ("未保存", 3),
        ("译文", 5),
        ("译文", 5),
    ]

    _ok(history.restore(empty.identity, context))
    reopened = _ok(services.current_project_opener.prepare_active(context)).records.active
    assert reopened.project.envelope.data["sources"] == []
    assert reopened.variant.snapshot().source_fingerprints == reopened.variant.snapshot().entries == ()


def test_pending_addition_does_not_create_partial_snapshot(project):
    services, _, context, source, path, _ = project
    other = source.with_name("second.xml")
    _xml(other, [(4, "Four")])
    commands = services.gui_project_commands
    _ok(commands.add_source(ProjectSourceRequest(str(other), FormatId.XML_EET), context))
    _assert_rejected(services, context, path)
    _ok(commands.save(context))
    _ok(commands.save_snapshot("新增后", context))
    (saved,) = services.project_snapshots.list(context)
    active = services.project_lifecycle.active
    frozen = ProjectHistory(services.projects).load(saved.identity, active.formal_variant_ref)
    assert frozen == active.variant.snapshot()


@pytest.fixture
def paired(services, tmp_path):
    source, translated = tmp_path / "source.esp", tmp_path / "translated.esp"
    _plugin(source, [(0x800, "One")])
    _plugin(translated, [(0x800, "Translated")])
    context, path = _create(services, source, translated=translated)
    _ok(services.gui_project_commands.save_snapshot("配对来源", context))
    (saved,) = services.project_snapshots.list(context)
    return context, path, saved


def test_removing_folded_registration_requires_save_even_with_identical_entries(services, paired):
    context, path, saved = paired
    active = services.project_lifecycle.active
    before = active.variant.snapshot()
    folded_id = active.project.envelope.data["source_relations"][0]["from_source_id"]
    _ok(services.gui_project_commands.remove_source(folded_id, context))
    assert services.project_lifecycle.active.variant.snapshot() == before
    _assert_rejected(services, context, path)
    rejected = services.project_snapshots.restore(saved.identity, context)
    assert not rejected.is_success and "先保存" in rejected.diagnostics[0].message
    assert services.project_lifecycle.active.dirty
    assert services.project_snapshots.list(context) == (saved,)


def test_restore_folded_registration_round_trips_without_reverting_new_reference_or_binding(services, paired, tmp_path):
    context, path, saved = paired
    commands = services.gui_project_commands
    snapshots = services.project_snapshots
    active = services.project_lifecycle.active
    original = services.projects.read_snapshot(active.project_ref).envelope.data
    (relation,) = original["source_relations"]
    _ok(commands.remove_source(relation["from_source_id"], context))
    key = active.variant.snapshot().entries[0].entry_key
    _ok(commands.update_entry(key, context, translation="Later", stage=3))
    _ok(commands.save(context))
    _ok(services.project_management.rename("Renamed", context))
    binding = ParaTranzProjectBinding(42, "Local", "https://example.invalid")
    _ok(services.project_remote_bindings.set_paratranz_binding(binding, context))
    project_id = active.project_ref.identity
    store = services.projects.store_for(project_id)
    (info,) = store.sources()
    moved = tmp_path / "Moved.esp"
    _plugin(moved, [(0x800, "One")])
    assert services.projects.update_source_reference(
        project_id,
        relation["to_source_id"],
        info.namespace,
        expected_fingerprint=info.fingerprint,
        expected_path=info.reference_path,
        reference_path=str(moved),
    )
    before = services.projects.read_snapshot(active.project_ref).envelope.data
    assert len(before["sources"]) == 1 and before["source_relations"] == []

    _ok(snapshots.restore(saved.identity, context))
    _ok(commands.save(context))
    reopened = _ok(services.current_project_opener.open_path(path, context))
    data = services.project_lifecycle.active.project.envelope.data
    assert data["sources"] == original["sources"] and data["source_relations"] == [relation]
    assert data["name"] == "Renamed" and data["remote_bindings"]["paratranz"] == binding.to_dict()
    assert reopened["hydrations"][0].reference_location == str(moved)
    assert services.project_lifecycle.active.variant.snapshot().entries[0].translation == "Translated"

    (backup,) = (item for item in snapshots.list(context) if item.identity != saved.identity)
    _ok(snapshots.restore(backup.identity, context))
    _ok(commands.save(context))
    reopened = _ok(services.current_project_opener.prepare_active(context)).records.active
    assert reopened.project.envelope.data == before
    assert reopened.variant.snapshot().entries[0].translation == "Later"
    assert store.sources()[0].reference_path == str(moved)


def test_folded_restore_failure_rolls_back_registration_and_backup(services, paired, monkeypatch):
    context, path, saved = paired
    commands = services.gui_project_commands
    data = services.project_lifecycle.active.project.envelope.data
    _ok(commands.remove_source(data["source_relations"][0]["from_source_id"], context))
    _ok(commands.save(context))
    current = services.project_lifecycle.active
    persisted = Path(path).read_bytes()

    def fail_write(*args):
        raise OSError("injected snapshot restore failure")

    with monkeypatch.context() as patch:
        patch.setattr(historical_restore, "write_variant", fail_write)
        failed = services.project_snapshots.restore(saved.identity, context)

    assert not failed.is_success
    assert services.project_lifecycle.active is current and not current.dirty
    assert services.project_snapshots.list(context) == (saved,)
    assert Path(path).read_bytes() == persisted
    _ok(services.project_snapshots.restore(saved.identity, context))
    assert len(services.project_lifecycle.active.project.envelope.data["sources"]) == 2


@pytest.mark.parametrize("damage", ["empty", "no_relation", "namespace", "fingerprint"])
def test_snapshot_registry_must_match_materialized_sources_before_restore(services, paired, damage):
    context, path, saved = paired
    with project_connection(path, write=True) as connection:
        settings = json.loads(connection.execute("SELECT source_settings FROM named_snapshot").fetchone()[0])
        primary = next(item for item in settings["sources"] if item["legacy"]["role"] == "primary")
        if damage == "empty":
            settings = {"sources": [], "source_relations": []}
        elif damage == "no_relation":
            settings["source_relations"] = []
        elif damage == "namespace":
            primary["legacy"]["namespace"] = "source:unrelated"
        else:
            primary["fingerprint"] = "f" * 64
        connection.execute("UPDATE named_snapshot SET source_settings = ?", (json.dumps(settings),))
    current = services.project_lifecycle.active
    persisted = Path(path).read_bytes()

    failed = services.project_snapshots.restore(saved.identity, context)

    assert not failed.is_success and "来源登记" in failed.diagnostics[0].message
    assert services.project_lifecycle.active is current and not current.dirty
    assert services.project_snapshots.list(context) == (saved,)
    assert Path(path).read_bytes() == persisted


@pytest.mark.parametrize("changed", ["source_relations", "source_registry_diagnostics"])
def test_registry_only_restore_uses_snapshot_business_fields_and_keeps_current_settings(services, paired, changed):
    context, path, saved = paired
    active = services.project_lifecycle.active
    current = services.projects.read_snapshot(active.project_ref).envelope.data
    with project_connection(path, write=True) as connection:
        settings = json.loads(connection.execute("SELECT source_settings FROM named_snapshot").fetchone()[0])
        if changed == "source_relations":
            settings[changed][0]["alignment_version"] = "2"
        else:
            settings[changed] = [{"code": "TEST", "source_id": settings["sources"][0]["source_id"]}]
        settings[TEXT_INPUT_ENCODING] = "cp1252"
        settings[TEXT_OUTPUT_ENCODING] = "cp936"
        settings["name"] = "Unrelated"
        connection.execute("UPDATE named_snapshot SET source_settings = ?", (json.dumps(settings),))

    _ok(services.project_snapshots.restore(saved.identity, context))

    data = _ok(services.current_project_opener.prepare_active(context)).records.active.project.envelope.data
    assert data == {**current, changed: settings[changed]}


@pytest.mark.parametrize("registered", [True, False])
def test_legacy_restore_across_source_revisions_requires_registration_and_keeps_codec_pair(project, registered):
    services, _, context, _, path, source_id = project
    commands = services.gui_project_commands
    _ok(commands.save_snapshot("旧编码快照", context))
    (saved,) = services.project_snapshots.list(context)
    _ok(commands.remove_source(source_id, context))
    _ok(commands.save(context))
    with project_connection(path, write=True) as connection:
        settings = json.loads(connection.execute("SELECT source_settings FROM named_snapshot").fetchone()[0])
        if not registered:
            settings = {}
        settings[TEXT_INPUT_ENCODING] = "cp1252"
        settings[TEXT_OUTPUT_ENCODING] = "cp936"
        connection.execute("UPDATE named_snapshot SET source_settings = ?", (json.dumps(settings),))
    persisted = Path(path).read_bytes()

    result = services.project_snapshots.restore(saved.identity, context)

    if not registered:
        assert not result.is_success and "来源登记不完整" in result.diagnostics[0].message
        assert Path(path).read_bytes() == persisted
        return
    _ok(result)
    data = _ok(services.current_project_opener.prepare_active(context)).records.active.project.envelope.data
    assert (data[TEXT_INPUT_ENCODING], data[TEXT_OUTPUT_ENCODING]) == ("cp1252", "cp936")


@pytest.mark.parametrize("legacy", ["omitted_registry", "reordered_registry"])
def test_equivalent_legacy_snapshot_only_restores_variant(services, paired, legacy):
    context, path, saved = paired
    current = services.project_lifecycle.active
    with project_connection(path, write=True) as connection:
        settings = json.loads(connection.execute("SELECT source_settings FROM named_snapshot").fetchone()[0])
        if legacy == "omitted_registry":
            settings = {}
        else:
            settings["sources"].reverse()
            settings.pop("source_registry_diagnostics", None)
        settings[TEXT_INPUT_ENCODING] = "cp1252"
        connection.execute("UPDATE named_snapshot SET source_settings = ?", (json.dumps(settings),))
    _ok(services.project_management.rename("Current name", context))
    key = current.variant.snapshot().entries[0].entry_key
    _ok(services.gui_project_commands.update_entry(key, context, translation="Draft", stage=1))
    persisted = Path(path).read_bytes()

    _ok(services.project_snapshots.restore(saved.identity, context))

    assert services.project_lifecycle.active.variant.snapshot().entries[0].translation == "Translated"
    assert services.project_lifecycle.active.dirty
    assert services.project_snapshots.list(context) == (saved,)
    assert Path(path).read_bytes() == persisted


def test_stale_window_cannot_mix_identical_plugin_bytes_with_new_localized_text(services, tmp_path):
    source = tmp_path / "localized.esp"
    strings = tmp_path / "Strings" / "localized_English.strings"
    _plugin(source, [(0x800, 1)], localized=True)
    _strings(strings, "Original")
    context, path = _create(services, source)
    with closing(
        build_persistence_v2_services(
            services.projects.root, id_factory=lambda: uuid4().hex, timestamp_factory=lambda: "now"
        )
    ) as second:
        _ok(second.current_project_opener.open_path(path, context))
        stale = second.project_lifecycle.active.variant.snapshot()
        _strings(strings, "Changed")
        preview = _preview(services, path, source, context)
        _ok(services.project_source_updates.commit(preview.token, context))
        current = services.project_lifecycle.active.variant.snapshot()
        assert current.source_fingerprints == stale.source_fingerprints
        history = services.project_snapshots.list(context)
        persisted = Path(path).read_bytes()

        rejected = second.gui_project_commands.save_snapshot("过期窗口", context)

        assert not rejected.is_success and "重新打开" in rejected.diagnostics[0].message
        assert second.project_lifecycle.active.variant.snapshot() == stale
        assert services.project_snapshots.list(context) == history
        assert Path(path).read_bytes() == persisted


@pytest.mark.parametrize("mismatch", ["fingerprint", "missing", "unknown"])
def test_snapshot_rejects_mismatched_variant_even_when_project_revision_matches(project, mismatch):
    services, _, context, _, path, _ = project
    lifecycle = services.project_lifecycle
    snapshot = lifecycle.active.variant.snapshot()
    fingerprints, entries = snapshot.source_fingerprints, snapshot.entries
    if mismatch == "fingerprint":
        fingerprints = (replace(fingerprints[0], sha256="f" * 64),)
    elif mismatch == "missing":
        entries = entries[1:]
    else:
        unknown = replace(entries[0].entry_key, local_key="unknown")
        entries = (replace(entries[0], entry_key=unknown), *entries[1:])
    change = VariantChangeSet(snapshot.ref, snapshot.revision, fingerprints, entries, (), context.run_id)
    project_revision = lifecycle.active.project.envelope.revision
    _ok(lifecycle.commit_active_variant(change, context, expected_project_revision=project_revision))
    _assert_rejected(services, context, path)


@pytest.mark.parametrize("damage", ["missing_states", "missing_source"])
def test_legacy_mixed_snapshot_cannot_change_active_or_saved_content(project, damage):
    services, _, context, _, path, source_id = project
    commands = services.gui_project_commands
    history = services.project_snapshots
    _ok(commands.save_snapshot("旧快照", context))
    (saved,) = history.list(context)
    _ok(commands.remove_source(source_id, context))
    _ok(commands.save(context))
    with project_connection(path, write=True) as connection:
        if damage == "missing_states":
            connection.execute("DELETE FROM snapshot_entry_state WHERE snapshot_id = ?", (saved.identity,))
        else:
            connection.execute("DELETE FROM snapshot_source WHERE snapshot_id = ?", (saved.identity,))
    active = services.project_lifecycle.active
    persisted = Path(path).read_bytes()

    failed = history.restore(saved.identity, context)

    assert not failed.is_success and "不完整" in failed.diagnostics[0].message
    assert services.project_lifecycle.active is active and not active.dirty
    assert active.variant.snapshot().entries == ()
    assert history.list(context) == (saved,)
    assert Path(path).read_bytes() == persisted
    if damage == "missing_states":
        with pytest.raises(ProjectStoreError, match="不完整"):
            ProjectHistory(services.projects).read_page(saved.identity, active.formal_variant_ref)


def test_paged_snapshot_includes_unloaded_edits_and_tombstones_in_batches(services, tmp_path, monkeypatch):
    source = tmp_path / "large.xml"
    _xml(source, [(i, f"Original {i}") for i in range(1, 206)])
    commands = services.gui_project_commands
    context = RequestContext("gui", run_id="paged-snapshot")
    request = ProjectProvisioningRequest("Paged", source=ProjectSourceRequest(str(source), FormatId.XML_EET))
    _ok(commands.create_project(request, context))
    opener = services.current_project_opener
    _ok(opener.activate(_ok(opener.prepare_active(context, paged=True)), context))
    lifecycle = services.project_lifecycle
    active = lifecycle.active
    snapshot = active.variant.snapshot()
    assert isinstance(snapshot.entries, DeferredVariantRows)
    edited = replace(snapshot.entries[204], translation="跨页修改", stage=3)
    removed = replace(snapshot.entries[0], tombstone=True)
    changes = VariantChangeSet(
        snapshot.ref,
        snapshot.revision,
        snapshot.source_fingerprints,
        snapshot.entries.patched((edited, removed)),
        (),
        context.run_id,
        sparse_entries=(edited, removed),
    )
    _ok(lifecycle.commit_active_variant(changes, context, expected_project_revision=active.project.envelope.revision))
    statements = []
    connect = sqlite3.connect

    def trace(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", trace)
        _ok(commands.save_snapshot("分页", context))

    assert sum("source_entry" in sql.lower() for sql in statements) < 20
    assert lifecycle.active.dirty
    (saved,) = services.project_snapshots.list(context)
    history = ProjectHistory(services.projects)
    rows = history.read_page(saved.identity, snapshot.ref, limit=500)
    assert len(rows) == 205 and rows[0].state == removed and rows[-1].state == edited
    assert history.load(saved.identity, snapshot.ref).entries == tuple(
        sorted(active.variant.snapshot().entries, key=lambda row: row.entry_key)
    )
