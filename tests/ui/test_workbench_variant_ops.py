# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""The Codex window must acknowledge an exact, fully installed translation version."""

from threading import Event, get_ident

from PyQt6.QtWidgets import QInputDialog, QMessageBox
import pytest

from tests.ui.test_project_creation_reuse import _until, shared_plugin_window as window_fixture
from transbridge.application.mod_tasks.types import TaskError
from transbridge.ui.coordinators.workbench_project_ops import create_project
from transbridge.ui.coordinators.workbench_variant_ops import create_variant, switch_variant

shared_plugin_window = window_fixture


@pytest.fixture(autouse=True)
def forbid_dialogs(monkeypatch):
    dialogs = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: dialogs.append("warning"))
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: dialogs.append("question"))
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args: dialogs.append("text"))
    yield
    assert not dialogs


def _call(window, operation, *, check=lambda: None, **params):
    gui_thread = get_ident()
    events = []

    def record(code):
        events.append((get_ident(), code, window.context.project_opening))

    operation(window, **params, check=check, done=lambda: record("ok"), fail=lambda code, _message: record(code))
    _until(lambda: bool(events) and window.foreground_worker is None and window.project_open_worker is None)
    [(thread, code, opening)] = events
    assert thread == gui_thread
    assert not opening
    return code


@pytest.mark.parametrize("shared_plugin_window", [False], indirect=True)
def test_empty_window_needs_a_project_but_version_creation_does_not_need_a_file(shared_plugin_window):
    window = shared_plugin_window.window
    view = window.context
    assert _call(window, create_variant, name="Empty", copy_active=False) == "PROJECT_REQUIRED"
    assert _call(window, switch_variant, variant_id="unknown") == "PROJECT_REQUIRED"
    assert _call(window, create_project, name="New", variant_name="First") == "ok"
    first = view.active_variant_id
    assert _call(window, create_variant, name="Empty", copy_active=False) == "ok"
    assert view.active_variant_id != first and not view.slots
    assert _call(window, switch_variant, variant_id=first) == "ok"
    assert view.active_variant == "First" and not view.slots


@pytest.mark.parametrize("copy_active", [False, True])
def test_create_activates_and_rereads_source_rows_before_acknowledgement(shared_plugin_window, copy_active):
    window = shared_plugin_window.window
    view = window.context
    original = view.active_version_identity
    original_rows = view.collection
    checked_on = []

    def check():
        checked_on.append(get_ident())

    assert _call(window, create_variant, check=check, name="校对稿", copy_active=copy_active) == "ok"
    assert any(thread != get_ident() for thread in checked_on)
    assert view.active_project_id == original[0] and view.active_variant_id != original[1]
    assert view.active_variant == "校对稿"
    assert view.collection is not original_rows
    assert next(iter(view.collection)).translation == ("Project A translation" if copy_active else "")
    assert not view.project_view_failed
    assert _call(window, switch_variant, variant_id=original[1]) == "ok"
    assert view.active_version_identity == original
    assert next(iter(view.collection)).translation == "Project A translation"


def test_switch_accepts_only_an_exact_variant_id_and_never_discards_edits(shared_plugin_window):
    window = shared_plugin_window.window
    view = window.context
    original = view.active_version_identity
    assert _call(window, switch_variant, variant_id=view.active_variant) == "VARIANT_NOT_FOUND"
    assert _call(window, switch_variant, variant_id=original[1]) == "ok"
    assert _call(window, create_variant, name="Draft", copy_active=False) == "ok"
    assert _call(window, create_variant, name="  DRAFT ", copy_active=True) == "VARIANT_NAME_EXISTS"
    target = view.active_version_identity
    entry = next(iter(view.collection))
    assert view.update_projected_entry(entry.identity, translation="Keep this draft").is_success
    assert _call(window, switch_variant, variant_id=original[1]) == "DIRTY_PROJECT"
    assert _call(window, create_variant, name="Later", copy_active=True) == "DIRTY_PROJECT"
    assert view.dirty and view.active_version_identity == target
    assert next(iter(view.collection)).translation == "Keep this draft"


@pytest.mark.parametrize("operation", [create_variant, switch_variant])
def test_revoking_before_worker_commit_leaves_version_untouched(shared_plugin_window, operation):
    window = shared_plugin_window.window
    gui_thread = get_ident()
    first = window.context.active_variant_id
    if operation is switch_variant:
        assert _call(window, create_variant, name="Another", copy_active=True) == "ok"
        params = dict(variant_id=first)
    else:
        params = dict(name="Another", copy_active=True)
    before = window.context.project_variants

    def check():
        if get_ident() != gui_thread:
            raise TaskError("CANCELLED", "Cancelled by test.")

    assert _call(window, operation, check=check, **params) == "CANCELLED"
    assert window.context.project_variants == before
    assert not window.context.project_view_failed


def test_late_revocation_does_not_skip_refresh_after_creation(shared_plugin_window, monkeypatch):
    window = shared_plugin_window.window
    commit = window.project_commands.create_variant
    revoked = Event()

    def revoke_after_commit(*args, **kwargs):
        result = commit(*args, **kwargs)
        revoked.set()
        return result

    def check():
        if revoked.is_set():
            raise TaskError("CANCELLED", "Revoked after commit.")

    monkeypatch.setattr(window.project_commands, "create_variant", revoke_after_commit)
    assert _call(window, create_variant, name="Blank", copy_active=False, check=check) == "ok"
    assert revoked.is_set()
    assert window.context.active_variant == "Blank"
    assert next(iter(window.context.collection)).translation == ""
    assert not window.context.project_view_failed


def test_failed_refresh_leaves_committed_version_protected(shared_plugin_window, monkeypatch):
    window = shared_plugin_window.window

    def busy(_identity, _success, fail, *, interactive):
        assert not interactive
        fail("PROJECT_VIEW_STALE", "Rejected by test")
        return False

    monkeypatch.setattr(window.project_coordinator, "refresh_created_project", busy)
    assert _call(window, create_variant, name="Blank", copy_active=False) == "PROJECT_VIEW_STALE"
    assert window.context.active_variant == "Blank"
    assert window.context.project_view_failed
    assert window.context.editable_projection() is None
