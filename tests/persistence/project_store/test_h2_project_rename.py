# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Project metadata commits must leave source edits for the explicit save."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event
from uuid import uuid4

import pytest

from tests.plugin_fixtures import write_plugin
from transbridge.application.contracts import RequestContext
from transbridge.application.io import FormatId
from transbridge.application.projects import ProjectProvisioningRequest, ProjectSourceRequest
from transbridge.application.projects.remote_binding import ParaTranzProjectBinding
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.persistence.project_store import lifecycle as storage
from transbridge.persistence.v2.deferred_variant_rows import DeferredVariantRows


def _workspace(tmp_path):
    return closing(
        build_persistence_v2_services(
            tmp_path / "workspace",
            id_factory=lambda: uuid4().hex,
            timestamp_factory=lambda: "2026-12-12T00:00:00+08:00",
        )
    )


def _ok(result):
    assert result.is_success, result.diagnostics
    return result.value


def _create_project(services, tmp_path, context):
    source = write_plugin(tmp_path / "Original.esp", [(0x800 + i, f"Npc{i}", f"Name {i}") for i in range(3)])
    request = ProjectProvisioningRequest("Original", source=ProjectSourceRequest(str(source), FormatId.PLUGIN_SSE))
    _ok(services.gui_project_commands.create_project(request, context))
    active = services.project_lifecycle.active
    assert len(active.variant.snapshot().entries) == 3
    (registration,) = active.project.envelope.data["sources"]
    return registration["source_id"]


def _remove_only_source(services, tmp_path, context):
    source_id = _create_project(services, tmp_path, context)
    _ok(services.gui_project_commands.remove_source(source_id, context))
    assert services.project_lifecycle.active.variant.snapshot().entries == ()
    assert services.project_lifecycle.active.dirty


def _open_current(services, context, *, paged=False):
    opener = services.current_project_opener
    prepared = _ok(opener.prepare_active(context, paged=paged))
    _ok(opener.activate(prepared, context))
    return services.project_lifecycle.active


def test_removed_entries_do_not_return_after_rename_save_and_restart(tmp_path):
    context = RequestContext("gui", run_id="rename-save")
    with _workspace(tmp_path) as services:
        _remove_only_source(services, tmp_path, context)
        _ok(services.project_management.rename("Renamed", context))
        assert services.project_lifecycle.active.dirty
        assert not _ok(services.gui_project_commands.save(context))["dirty"]

    with _workspace(tmp_path) as restarted:
        reopened = _open_current(restarted, context)
        assert reopened.project.envelope.data["name"] == "Renamed"
        assert reopened.project.envelope.data["sources"] == []
        assert not reopened.dirty
        assert reopened.variant.snapshot().entries == ()
        assert reopened.variant.snapshot().source_fingerprints == ()


@pytest.mark.parametrize("operation", ["rename", "save"])
def test_write_failure_preserves_consistent_sources_and_allows_retry(tmp_path, monkeypatch, operation):
    context = RequestContext("gui", run_id="rename-rollback")
    with _workspace(tmp_path) as services:
        _remove_only_source(services, tmp_path, context)
        if operation == "save":
            _ok(services.project_management.rename("Renamed", context))
        before = services.project_lifecycle.active
        write = storage._write_project if operation == "rename" else storage.save_sources

        def fail_after_write(*args):
            write(*args)
            raise OSError("injected write failure")

        with monkeypatch.context() as patch:
            patch.setattr(storage, write.__name__, fail_after_write)
            result = (
                services.project_management.rename("Renamed", context)
                if operation == "rename"
                else services.gui_project_commands.save(context)
            )
        assert not result.is_success
        expected_code = "PROJECT_UPDATE_COMMIT_FAILED" if operation == "rename" else "ACTIVE_SAVE_FAILED"
        assert result.diagnostics[0].code == expected_code
        assert services.project_lifecycle.active is before
        assert before.dirty
        persisted = _ok(services.current_project_opener.prepare_active(context))
        assert persisted.name == ("Original" if operation == "rename" else "Renamed")
        assert len(persisted.sources) == 1
        assert len(persisted.records.active.variant.snapshot().entries) == 3
        assert persisted.records.active.persisted_project_revision == before.persisted_project_revision

        _ok(services.project_management.rename("Renamed", context))
        _ok(services.gui_project_commands.save(context))
        retried = _ok(services.current_project_opener.prepare_active(context))
        assert retried.name == "Renamed"
        assert retried.sources == ()
        assert retried.records.active.variant.snapshot().entries == ()


def test_stale_window_cannot_overwrite_an_external_rename_with_pending_removal(tmp_path):
    context = RequestContext("gui", run_id="rename-conflict")
    with _workspace(tmp_path) as first, _workspace(tmp_path) as second:
        _remove_only_source(first, tmp_path, context)
        _open_current(second, context)
        _ok(second.project_management.rename("Second", context))

        rejected = first.project_management.rename("First", context)
        assert not rejected.is_success
        assert rejected.diagnostics[0].code == "PROJECT_UPDATE_PERSISTED_STALE"
        assert not first.gui_project_commands.save(context).is_success
        assert first.project_lifecycle.active.dirty
        persisted = _ok(first.current_project_opener.prepare_active(context))
        assert persisted.name == "Second"
        assert len(persisted.sources) == 1
        assert len(persisted.records.active.variant.snapshot().entries) == 3


def test_stale_removal_after_rename_rolls_back_when_another_window_saved_a_translation(tmp_path):
    context = RequestContext("gui", run_id="rename-variant-conflict")
    with _workspace(tmp_path) as first, _workspace(tmp_path) as second:
        _remove_only_source(first, tmp_path, context)
        _ok(first.project_management.rename("Renamed", context))
        writer = _open_current(second, context)
        key = writer.variant.snapshot().entries[0].entry_key
        _ok(second.gui_project_commands.update_entry(key, context, translation="Newer", stage=1))
        _ok(second.gui_project_commands.save(context))

        assert not first.gui_project_commands.save(context).is_success
        assert first.project_lifecycle.active.dirty
        persisted = _ok(first.current_project_opener.prepare_active(context))
        assert persisted.name == "Renamed"
        assert len(persisted.sources) == 1
        assert persisted.records.active.variant.snapshot().entries[0].translation == "Newer"


def test_repeated_metadata_changes_preserve_pending_source_replacement(tmp_path):
    context = RequestContext("gui", run_id="rename-metadata")
    with _workspace(tmp_path) as services:
        _remove_only_source(services, tmp_path, context)
        replacement = write_plugin(tmp_path / "Replacement.esp", [(0x800, "Other", "Replacement")])
        _ok(services.gui_project_commands.add_source(ProjectSourceRequest(str(replacement)), context))
        binding = ParaTranzProjectBinding(42, "Local test", "https://example.invalid")
        _ok(services.project_remote_bindings.set_paratranz_binding(binding, context))
        _ok(services.project_management.rename("Renamed", context))
        persisted = _ok(services.current_project_opener.prepare_active(context))
        assert persisted.name == "Renamed"
        assert persisted.sources[0]["display_name"] == "Original.esp"
        assert persisted.records.active.project.envelope.data["remote_bindings"]["paratranz"] == binding.to_dict()

        _ok(services.project_remote_bindings.clear_paratranz_binding(context))
        active = services.project_lifecycle.active
        saved = services.projects.read_snapshot(active.project_ref)
        assert "remote_bindings" not in saved.envelope.data
        assert active.persisted_project_revision == saved.envelope.revision < active.project.envelope.revision
        assert active.dirty
        _ok(services.gui_project_commands.save(context))
        persisted = _ok(services.current_project_opener.prepare_active(context))
        assert [source["display_name"] for source in persisted.sources] == ["Replacement.esp"]
        assert len(persisted.records.active.variant.snapshot().entries) == 1


def test_paged_rename_accepts_unsaved_edits_but_is_rejected_until_save_is_acknowledged(tmp_path, monkeypatch):
    context = RequestContext("gui", run_id="rename-paged")
    with _workspace(tmp_path) as setup:
        source_id = _create_project(setup, tmp_path, context)

    with _workspace(tmp_path) as services:
        active = _open_current(services, context, paged=True)
        entries = active.variant.snapshot().entries
        assert isinstance(entries, DeferredVariantRows)
        commands = services.gui_project_commands
        _ok(commands.update_entry(entries[0].entry_key, context, translation="Edited", stage=1))
        _ok(services.project_management.rename("Draft", context))
        assert services.project_lifecycle.active.dirty
        persisted = _ok(services.current_project_opener.prepare_active(context))
        assert persisted.name == "Draft"
        assert persisted.records.active.variant.snapshot().entries[0].translation == ""

        committed, resume = Event(), Event()
        commit = storage.ProjectLifecycleStore.commit

        def pause_after_commit(store, transaction_id):
            result = commit(store, transaction_id)
            if not committed.is_set():
                committed.set()
                assert resume.wait(10)
            return result

        with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as pool:
            patch.setattr(storage.ProjectLifecycleStore, "commit", pause_after_commit)
            saving = pool.submit(commands.save, context)
            try:
                assert committed.wait(10)
                renamed = services.project_management.rename("Final", context)
            finally:
                resume.set()
            assert not _ok(saving.result(timeout=10))["dirty"]

        current = services.project_lifecycle.active
        assert tuple(current.variant.snapshot().entries)[0].translation == "Edited"
        assert not renamed.is_success
        assert renamed.diagnostics[0].code == "ACTIVE_SAVE_IN_PROGRESS"
        assert current.project.envelope.data["name"] == "Draft"
        assert services.projects.read_snapshot(current.project_ref).envelope.data["name"] == "Draft"
        _ok(services.project_management.rename("Final", context))
        _ok(commands.remove_source(source_id, context))
        _ok(commands.save(context))
        persisted = _ok(services.current_project_opener.prepare_active(context))
        assert persisted.name == "Final"
        assert persisted.sources == ()
        assert persisted.records.active.variant.snapshot().entries == ()
