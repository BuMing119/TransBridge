# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Work through the desktop's real local project lifecycle, with no dialogs or network."""

from threading import Event

from PyQt6.QtCore import QThread
from PyQt6.QtWidgets import QApplication, QMessageBox
import pytest

from tests.ui.test_project_creation_reuse import _until, shared_plugin_window as _shared_plugin_window
from transbridge.application.mod_tasks.types import TaskError
from transbridge.ui.coordinators import project_open_operation
from transbridge.ui.coordinators.workbench_project_ops import create_project, open_project

shared_plugin_window = _shared_plugin_window


@pytest.fixture
def window(shared_plugin_window, monkeypatch):
    host = shared_plugin_window.window
    host.context.project_catalog = shared_plugin_window.services.project_catalog
    dialogs = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_: dialogs.append("warning"))
    monkeypatch.setattr(QMessageBox, "question", lambda *_: dialogs.append("question"))
    yield host
    assert not dialogs


def _call(host, operation, *, check=lambda: None, **params):
    calls = []

    def finish(code="completed", message=""):
        calls.append((code, message, QThread.currentThread()))

    operation(host, **params, check=check, done=finish, fail=finish)
    _until(lambda: calls and host.project_open_worker is None and host.foreground_worker is None)
    assert len(calls) == 1
    code, message, thread = calls[0]
    assert thread is QApplication.instance().thread()
    assert host.current_project_opener.directory not in message
    assert not host.context.project_opening
    return code


@pytest.mark.parametrize("shared_plugin_window", [False], indirect=True)
def test_empty_window_can_create_and_reopen_exact_project_without_dialogs(window):
    ctx = window.context
    assert not ctx.active_version_identity
    assert _call(window, create_project, name="Game", variant_name="繁體版") == "completed"
    first = ctx.active_version_identity
    assert first and ctx.project_name == "Game" and ctx.active_variant == "繁體版"
    assert not ctx.project_sources and ctx.active_slot is None
    assert window.mode_tabs.currentIndex() == 0
    assert _call(window, create_project, name="Game", variant_name="简体版") == "PROJECT_NAME_EXISTS"
    assert ctx.active_version_identity == first
    assert _call(window, create_project, name="Game 2", variant_name="简体版") == "completed"
    assert ctx.active_version_identity != first
    assert _call(window, open_project, project_id=first[0]) == "completed"
    assert ctx.active_version_identity == first and ctx.active_variant == "繁體版"


def test_invalid_project_inputs_and_dirty_changes_preserve_active_window(window):
    ctx = window.context
    original = ctx.active_version_identity
    assert _call(window, open_project, project_id="../project.sqlite3") == "INVALID_ARGUMENT"
    assert _call(window, open_project, project_id="missing") == "PROJECT_NOT_FOUND"
    assert _call(window, create_project, name="  ", variant_name="Default") == "INVALID_ARGUMENT"
    assert _call(window, create_project, name="new", variant_name="bad\tname") == "INVALID_ARGUMENT"
    key = next(iter(ctx.collection)).identity
    assert ctx.update_projected_entry(key, translation="unsaved draft", stage=1).is_success
    assert _call(window, create_project, name="new", variant_name="Default") == "DIRTY_PROJECT"
    assert _call(window, open_project, project_id=original[0]) == "DIRTY_PROJECT"
    assert ctx.active_version_identity == original
    assert next(iter(ctx.collection)).translation == "unsaved draft"


def test_cancel_after_prepare_discards_new_project_preview(window, monkeypatch):
    ctx = window.context
    original = ctx.active_version_identity
    prepared = Event()
    commands = window.project_commands
    prepare, discard = commands.prepare_create, commands.discard_create
    discarded = []

    def prepare_then_cancel(*args):
        result = prepare(*args)
        assert result.is_success
        prepared.set()
        return result

    def observe_discard(*args):
        result = discard(*args)
        discarded.append(result.is_success)
        return result

    def check():
        if prepared.is_set():
            raise TaskError("CANCELLED", "Operation stopped.")

    monkeypatch.setattr(commands, "prepare_create", prepare_then_cancel)
    monkeypatch.setattr(commands, "discard_create", observe_discard)
    assert _call(window, create_project, name="New", variant_name="test", check=check) == "CANCELLED"
    assert discarded == [True]
    assert ctx.active_version_identity == original and len(ctx.project_catalog.list_projects().projects) == 1


def test_cancel_after_detached_view_is_ready_releases_leases_without_switch(window, monkeypatch):
    ctx = window.context
    first = ctx.active_version_identity
    assert _call(window, create_project, name="Second", variant_name="test") == "completed"
    second = ctx.active_version_identity
    prepared = Event()
    original = project_open_operation._prepare_paged_workbench_view

    def cancel(*args):
        view = original(*args)
        prepared.set()
        return view

    def check():
        if prepared.is_set():
            raise TaskError("CANCELLED", "Operation stopped.")

    monkeypatch.setattr(project_open_operation, "_prepare_paged_workbench_view", cancel)
    assert _call(window, open_project, project_id=first[0], check=check) == "CANCELLED"
    assert ctx.active_version_identity == second and not ctx.project_sources
    assert _call(window, open_project, project_id=first[0]) == "completed"
    assert ctx.active_version_identity == first
    assert next(iter(ctx.collection)).translation == "Project A translation"


def test_reload_installed_project_once_without_losing_callback_identity(window, monkeypatch):
    ctx = window.context
    original = ctx.active_version_identity
    assert _call(window, create_project, name="Second", variant_name="test") == "completed"
    installed = []
    install = ctx.install_project_open

    def transient_failure(*args, **kwargs):
        installed.append(args[0])
        return len(installed) > 1 and install(*args, **kwargs)

    monkeypatch.setattr(ctx, "install_project_open", transient_failure)
    assert _call(window, open_project, project_id=original[0]) == "completed"
    assert ctx.active_version_identity == original and len(installed) == 2


def test_unsubmitted_materialized_edits_block_both_activation_paths(window, monkeypatch):
    ctx = window.context
    before = ctx.active_version_identity
    monkeypatch.setattr(ctx, "authoritative_projection_diverged", lambda: True)
    assert _call(window, open_project, project_id=before[0]) == "PROJECTION_AUTHORITY_DIVERGED"
    assert _call(window, create_project, name="Second", variant_name="test") == "PROJECTION_AUTHORITY_DIVERGED"
    assert ctx.active_version_identity == before and not ctx.project_view_failed


def test_worker_start_failure_reports_once_and_does_not_open_a_popup(window, monkeypatch):
    def no_start(_run, **_kwargs):
        raise RuntimeError("Simulate allocation failure.")

    before = window.context.active_version_identity
    monkeypatch.setattr(project_open_operation, "ApiWorker", no_start)
    assert _call(window, open_project, project_id=before[0]) == "PROJECT_OPEN_FAILED"
    assert window.context.active_version_identity == before and window.workbench.isEnabled()


def test_wrong_candidate_is_rejected_before_activation_even_with_a_valid_requested_id(window, monkeypatch):
    ctx = window.context
    requested = ctx.active_project_id
    assert _call(window, create_project, name="Second", variant_name="test") == "completed"
    protected = ctx.active_version_identity
    opener = window.current_project_opener
    wrong = opener.prepare_active(window.runtime_context, paged=True)
    assert wrong.is_success and wrong.value.project_ref.identity.value == protected[0]
    monkeypatch.setattr(opener, "prepare_identity", lambda *args, **kwargs: wrong)
    attempts = []
    monkeypatch.setattr(opener, "activate", lambda *args, **kwargs: attempts.append(args))
    assert _call(window, open_project, project_id=requested) == "PROJECT_CHANGED"
    assert not attempts and ctx.active_version_identity == protected


def test_late_revocation_cannot_skip_installation_after_project_commit(window, monkeypatch):
    original = window.project_commands.commit_create
    committed = Event()

    def commit(*args, **kwargs):
        result = original(*args, **kwargs)
        committed.set()
        return result

    def check():
        if committed.is_set():
            raise TaskError("CANCELLED", "Operation stopped.")

    monkeypatch.setattr(window.project_commands, "commit_create", commit)
    assert _call(window, create_project, name="New", variant_name="test", check=check) == "completed"
    assert committed.is_set() and window.context.project_name == "New"
    assert not window.context.project_view_failed and not window.context.project_sources
