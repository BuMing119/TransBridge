# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Nexus adaptation evidence follows the saved source revisions, including on failure."""

from dataclasses import replace
from pathlib import Path

import pytest

from tests.application.projects import test_source_update_plugin
from tests.application.projects.test_source_update_plugin import _create, _plugin, _strings
from transbridge.application.io import FormatId, Stage
from transbridge.application.projects import ProjectSourceRequest
from transbridge.application.projects.nexus_binding import (
    NexusAdaptation,
    NexusBindingCommands,
    NexusProjectBinding,
    NexusTrack,
    project_nexus_binding,
)
from transbridge.application.projects.remote_binding import ParaTranzProjectBinding, project_paratranz_binding
from transbridge.persistence.project_store import source_updates, variant_rows
from transbridge.persistence.project_store.connection import project_connection
from transbridge.persistence.project_store.history import ProjectHistory

services = test_source_update_plugin.services


def _ok(result):
    assert result.is_success, result.diagnostics
    return result.value


def _track(services, context, source_ids):
    commands = NexusBindingCommands(services.project_lifecycle, context)
    binding = NexusProjectBinding(tracks=(NexusTrack(1, "42", "123", source_ids),))
    _ok(commands.save(binding, commands.capture(), account_id=None))
    _ok(commands.confirm_adaptation(NexusAdaptation(1, "42", "123", "100", "1.0", source_ids), commands.capture()))
    return NexusAdaptation(1, "42", "123", "101", "1.1", source_ids)


def _versions(project):
    return [item.version_id for track in project_nexus_binding(project).tracks for item in track.evidence]


@pytest.fixture
def tracked(services, tmp_path):
    main, patch = tmp_path / "main.esp", tmp_path / "patch.esp"
    _plugin(main, [(0x800, "One"), (0x801, "Two")])
    _plugin(patch, [(0x802, "Three")])
    context, path = _create(services, main)
    commands = services.gui_project_commands
    _ok(commands.add_source(ProjectSourceRequest(str(patch), FormatId.PLUGIN_SSE), context))
    active = services.project_lifecycle.active
    for entry in active.variant.snapshot().entries:
        _ok(commands.update_entry(entry.entry_key, context, translation="译文", stage=Stage.REVIEWED.value))
    _ok(commands.save(context))
    for label in ("第二版", "第三版"):
        _ok(commands.create_variant(label, context, copy_active=True))
    updates = services.project_source_updates
    targets = _ok(updates.list_sources(path, context))
    evidence = _track(services, context, tuple(item.source_id for item in targets))
    _plugin(main, [(0x800, "One changed"), (0x801, "Two")])
    _plugin(patch, [(0x802, "Three"), (0x803, "Four")])
    pairs = tuple((target.source_id, target.location) for target in targets)
    return context, path, active.project_ref, pairs, evidence


def test_migration_publishes_adaptation_for_both_plugins_only_after_commit(services, tracked, monkeypatch):
    context, path, ref, pairs, evidence = tracked
    updates = services.project_source_updates
    before = services.projects.read_snapshot(ref)
    assert _versions(before) == ["100", "100"]
    preview = _ok(updates.prepare_batch(path, pairs, context, nexus_adaptation=evidence))
    assert preview.variant_count == 3 and preview.nexus_adaptation == evidence
    assert services.projects.read_snapshot(ref) == before

    def broken_view(event):
        raise RuntimeError("projection unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(services.project_lifecycle, "_event_publisher", broken_view)
        result = updates.commit(preview.token, context)
    _ok(result)
    assert result.diagnostics
    assert not updates.commit(preview.token, context).is_success
    current = source_updates.ProjectSourceRevisionStore(services.projects).read(ref)
    assert current.project.envelope.revision == before.envelope.revision + 1
    assert _versions(current.project) == ["101", "101"]
    assert _versions(services.project_lifecycle.active.project) == ["101", "101"]
    for variant in current.variants:
        assert len(ProjectHistory(services.projects).list(variant.ref)) == 1
        assert len(variant.entries) == 4
        assert sum(entry.stage == Stage.QUESTIONABLE and entry.translation == "译文" for entry in variant.entries) == 1
    with project_connection(Path(path)) as connection:
        for (settings,) in connection.execute("SELECT source_settings FROM named_snapshot"):
            assert "remote_bindings" not in settings
    _ok(services.current_project_opener.open_path(path, context))
    assert _versions(services.project_lifecycle.active.project) == ["101", "101"]


@pytest.mark.parametrize("failure", ["second_source", "evidence", "last_variant", "cancel", "input_changed"])
def test_failed_migration_rolls_back_evidence_sources_variants_and_backups(services, tracked, monkeypatch, failure):
    context, path, ref, pairs, evidence = tracked
    updates = services.project_source_updates
    store = source_updates.ProjectSourceRevisionStore(services.projects)
    before = store.read(ref)
    preview = _ok(updates.prepare_batch(path, pairs, context, nexus_adaptation=evidence))
    if failure == "input_changed":
        _plugin(Path(pairs[1][1]), [(0x802, "Changed after preview")])
    elif failure != "cancel":
        module, name, last = {
            "second_source": (variant_rows, "insert_source", 2),
            "evidence": (source_updates, "_write_project", 1),
            "last_variant": (source_updates, "write_variant", 3),
        }[failure]
        original = getattr(module, name)
        calls = 0

        def fail_write(*args, **kwargs):
            nonlocal calls
            result = original(*args, **kwargs)
            calls += 1
            if calls == last:
                raise OSError("transaction interrupted")
            return result

        monkeypatch.setattr(module, name, fail_write)
    assert not updates.commit(preview.token, context, cancelled=lambda: failure == "cancel").is_success
    if failure not in {"input_changed", "cancel"}:
        assert calls == last
    assert store.read(ref) == before
    assert _versions(services.project_lifecycle.active.project) == ["100", "100"]
    assert all(not ProjectHistory(services.projects).list(item.ref) for item in before.variants)


def test_partial_or_mismatched_selection_cannot_confirm_migration(services, tracked):
    context, path, ref, pairs, evidence = tracked
    updates = services.project_source_updates
    before = services.projects.read_snapshot(ref)
    for selected, requested in (
        (pairs[:1], evidence),
        (pairs[:1], replace(evidence, source_ids=evidence.source_ids[:1])),
        (pairs, replace(evidence, file_id="999")),
    ):
        assert not updates.prepare_batch(path, selected, context, nexus_adaptation=requested).is_success
    preview = _ok(updates.prepare_batch(path, pairs, context, nexus_adaptation=evidence))
    updates.discard(preview.token, context)
    assert not updates.commit(preview.token, context).is_success
    assert services.projects.read_snapshot(ref) == before


def test_newer_confirmation_invalidates_pending_migration(services, tracked):
    context, path, ref, pairs, evidence = tracked
    updates = services.project_source_updates
    preview = _ok(updates.prepare_batch(path, pairs, context, nexus_adaptation=evidence))
    commands = NexusBindingCommands(services.project_lifecycle, context)
    _ok(commands.confirm_adaptation(replace(evidence, version_id="102", version="1.2"), commands.capture()))
    assert not updates.commit(preview.token, context).is_success
    assert _versions(services.projects.read_snapshot(ref)) == ["102", "102"]
    assert not services.project_snapshots.list(context)


def test_lost_reply_requires_matching_adaptation_and_backup(services, tracked, monkeypatch):
    context, path, ref, pairs, evidence = tracked
    updates = services.project_source_updates
    before = services.projects.read_snapshot(ref)
    preview = _ok(updates.prepare_batch(path, pairs, context, nexus_adaptation=evidence))
    store = source_updates.ProjectSourceRevisionStore(services.projects)
    commit = source_updates.ProjectSourceRevisionStore.commit_batch

    def lose_reply(*args, **kwargs):
        commit(*args, **kwargs)
        raise OSError("lost commit reply")

    monkeypatch.setattr(source_updates.ProjectSourceRevisionStore, "commit_batch", lose_reply)
    _ok(updates.commit(preview.token, context))
    saved = store.read(ref)
    assert _versions(saved.project) == ["101", "101"]
    data = {**saved.project.envelope.data, "remote_bindings": before.envelope.data["remote_bindings"]}
    incorrect = replace(saved.project, envelope=replace(saved.project.envelope, data=data))
    assert store.committed_backup(incorrect, saved.variants, preview.token) is None


def test_same_plugin_bytes_new_strings_restore_and_manual_replace_invalidate_evidence(services, tmp_path):
    main = tmp_path / "main.esp"
    strings = tmp_path / "Strings" / "main_English.strings"
    _plugin(main, [(0x800, 1)], localized=True)
    _strings(strings, "Original")
    context, path = _create(services, main)
    updates = services.project_source_updates
    ref = services.project_lifecycle.active.project_ref
    (target,) = _ok(updates.list_sources(path, context))
    evidence = _track(services, context, (target.source_id,))
    _strings(strings, "Replacement")
    preview = _ok(updates.prepare_batch(path, ((target.source_id, main),), context, nexus_adaptation=evidence))
    _ok(updates.commit(preview.token, context))
    assert _versions(services.projects.read_snapshot(ref)) == ["101"]
    (saved,) = services.project_snapshots.list(context)
    paratranz = ParaTranzProjectBinding(99, "Other service", "https://example.invalid")
    _ok(services.project_remote_bindings.set_paratranz_binding(paratranz, context))
    _ok(services.project_snapshots.restore(saved.identity, context))
    restored = services.projects.read_snapshot(ref)
    assert _versions(restored) == []
    assert project_paratranz_binding(restored) == paratranz
    assert project_nexus_binding(restored).tracks[0].source_ids == (target.source_id,)
    commands = NexusBindingCommands(services.project_lifecycle, context)
    _ok(commands.confirm_adaptation(evidence, commands.capture()))
    manual = _ok(updates.prepare(path, target.source_id, str(main), context))
    _ok(updates.commit(manual.token, context))
    assert _versions(services.projects.read_snapshot(ref)) == []
    _ok(services.gui_project_commands.remove_source(target.source_id, context))
    _ok(services.gui_project_commands.save(context))
    removed = services.projects.read_snapshot(ref)
    assert project_nexus_binding(removed) is None
    assert project_paratranz_binding(removed) == paratranz
