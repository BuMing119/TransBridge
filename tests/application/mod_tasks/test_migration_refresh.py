# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Cross the queued Qt boundary during a real, local source migration."""

import os
from pathlib import Path
from threading import get_ident
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
import pytest

from tests.application.mod_tasks import test_migration as fixture
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.coordinators.mod_tasks import ModTasks

services = fixture.services
tracked = fixture.tracked
run = fixture.run


class _Window(QObject):
    editability = pyqtSignal()
    project = pyqtSignal()
    installed = pyqtSignal()
    variant = pyqtSignal()


def _migration_status(tasks, *, assistant=None):
    def call(method, params, operation_id=None):
        return tasks.handle("new-grant", method, params, operation_id, lambda: None, lambda: None)

    action = "nexus.migration_status"
    if assistant:
        job = tasks.assistant(assistant, action, {})
    else:
        job = call("tasks.start", {"action": action, "params": {}}, uuid4().hex)
    deadline = monotonic() + 10
    while job["status"] == "running" and monotonic() < deadline:
        QTest.qWait(5)
        params = {"id": job["id"]}
        job = tasks.assistant(assistant, "tasks.status", params) if assistant else call("tasks.status", params)
    assert job["status"] == "completed", job
    return job["result"]


def _check_reconnection(tasks, host, run, assistant, outcome, messages):
    for action in ("nexus.preview_migration", "nexus.migrate"):
        with pytest.raises(WorkbenchError, match="TASK_NOT_FOUND"):
            tasks.handle("new-grant", "tasks.status", {"id": action}, None, lambda: None, lambda: None)
    if outcome == "codex_late":
        assert _migration_status(tasks) == {"status": "unavailable"}
        return
    result = _migration_status(tasks)
    assert result == {
        "status": "committed",
        "refreshed": True,
        "variant_count": 3,
        "backup_path": result["backup_path"],
        "next": "可继续补译与复核。",
    }
    assert result["backup_path"].startswith("project-snapshot:") and result["backup_path"] in messages[-1]
    assert _migration_status(tasks, assistant=assistant) == result
    view = host.context
    if outcome == "codex":
        # Even with identical project, variant, installation and account, this is a different window.
        other = _Window()
        other.app_runtime = host.app_runtime
        other.context = copy = SimpleNamespace(**vars(view))
        copy.project_changed, copy.project_installed = other.project, other.installed
        copy.variant_changed, copy.project_editability_changed = other.variant, other.editability
        separate = ModTasks(copy, other)
        separate.services = run.nexus
        try:
            assert _migration_status(separate) == {"status": "unavailable"}
        finally:
            separate.close()
        assert _migration_status(tasks) == result
        view.project_open_generation += 1
        host.editability.emit()
    elif outcome == "codex_reinstalled":
        host.installed.emit()
    elif outcome == "codex_account":
        run.generation += 1
        run.nexus.config.generation = run.generation
    else:
        identity = view.active_version_identity
        if outcome == "codex_project":
            view.active_version_identity = ("other-project", identity[1])
            host.project.emit()
        else:
            view.active_version_identity = (identity[0], "other-variant")
            host.variant.emit()
        assert _migration_status(tasks) == {"status": "unavailable"}
        view.active_version_identity = identity
        host.project.emit()
    assert _migration_status(tasks) == {"status": "unavailable"}


@pytest.mark.parametrize(
    "outcome",
    [
        "success",
        "codex",
        "codex_reinstalled",
        "codex_project",
        "codex_variant",
        "codex_account",
        "codex_late",
        "codex_transient",
        "refresh_failed",
        "modified",
        "save_failed",
        "changed_before_save",
        "changed_before_commit",
        "busy",
        "cancel_waiting",
        "cancel",
    ],
)
def test_gui_thread_releases_view_and_never_repeats_a_commit(run, outcome, monkeypatch):
    app = QApplication.instance() or QApplication([])
    host = _Window()
    gui_thread = get_ident()
    view = run.ctx
    view.dirty = True
    view.project_revision = view.variant_revision = 1
    view.runtime_context = run.request
    view.project_installing = False
    view.project_changed, view.project_installed = host.project, host.installed
    view.variant_changed, view.project_editability_changed = host.variant, host.editability
    events = []
    messages = []
    codex = outcome.startswith("codex")

    def save(*, on_finished):
        assert get_ident() == gui_thread
        events.append("save")
        view.dirty = outcome == "save_failed"
        QTimer.singleShot(0, lambda: on_finished(not view.dirty))
        return True

    def begin():
        assert get_ident() == gui_thread
        events.append("begin")
        view.project_open_generation += 1
        view.project_opening = True
        view.project_editability_changed.emit()
        # Revocation during begin must not abort the already claimed submission.
        if codex:
            tasks.revoke("grant")
        if outcome == "cancel":
            call("tasks.cancel", {"id": migration["id"]})
        return view.project_open_generation

    def finish(token):
        assert get_ident() == gui_thread and token == view.project_open_generation
        events.append("finish")
        view.project_opening = False
        view.project_editability_changed.emit()
        return True

    def refresh(token, request, *, view_token, on_finished):
        assert get_ident() == gui_thread and request == run.request
        assert (token.project_id.value, token.variant_id.value) == view.active_version_identity
        events.append("refresh")
        if outcome != "refresh_failed":
            host.installed.emit()
        finish(view_token)
        if outcome == "codex_late":
            view.project_open_generation += 1
            host.installed.emit()
        QTimer.singleShot(0, lambda: on_finished(outcome != "refresh_failed"))
        return True

    view.begin_project_open, view.finish_project_open = begin, finish
    host.context = view
    host.app_runtime = SimpleNamespace(use_cases=run.use_cases, tasks=None)
    host.project_coordinator = SimpleNamespace(refresh_committed_sources=refresh)
    host.save_current_project_async = save
    host.show_message = lambda text, **_: messages.append(text)
    host.foreground_worker = object() if outcome in {"codex_transient", "changed_before_save"} else None
    host.project_open_worker = host.save_worker = None
    host.close_pending = False
    tasks = ModTasks(view, host)
    run.nexus.config.generation = run.generation
    tasks.services = run.nexus
    assistant = SimpleNamespace(
        assistant_gate=None,
        assistant_required=False,
        request_context=run.request,
        owner_id=run.request.owner_id,
        captured_version_identity=view.active_version_identity,
    )

    def call(action, params):
        if not codex:
            return tasks.assistant(assistant, action, params)
        if action.startswith("tasks."):
            return tasks.handle("grant", action, params, None, lambda: None, lambda: None)
        args = {"action": action, "params": params}
        return tasks.handle("grant", "tasks.start", args, action, lambda: None, lambda: None)

    def wait(job):
        deadline = monotonic() + 15
        while monotonic() < deadline:
            app.processEvents()
            QTest.qWait(5)
            if codex and "begin" in events:
                if "finish" in events:
                    return
                continue
            current = call("tasks.status", {"id": job["id"]})
            if current["status"] != "running":
                return current
            if current["progress"] == "正在等待工作台空闲…" and outcome != "busy":
                if outcome == "changed_before_save":
                    view.variant_revision += 1
                elif outcome == "changed_before_commit":
                    view.dirty = True
                elif outcome == "cancel_waiting":
                    call("tasks.cancel", {"id": job["id"]})
                host.foreground_worker = host.save_worker = None
        pytest.fail("Migration did not settle")

    try:
        source_id, path = run.pairs[0]
        preview = wait(call("nexus.preview_migration", {"source_id": source_id, "replacement_path": path}))
        if outcome == "changed_before_save":
            assert preview["error"]["code"] == "MIGRATION_STALE" and not events
            assert run.store.read(run.ref) == run.before
            return
        if outcome == "save_failed":
            assert preview["status"] == "failed" and events == ["save"]
            assert run.store.read(run.ref) == run.before
            return
        assert preview["status"] == "completed", preview
        if outcome == "modified":
            Path(path).write_bytes(b"changed")
        if outcome == "busy":
            monkeypatch.setattr("transbridge.ui.coordinators.workbench_navigation._ADMISSION_TIMEOUT", 0.25)
            host.foreground_worker = object()
        if outcome in {"codex_transient", "changed_before_commit", "cancel_waiting"}:
            host.save_worker = object()
        migration = call("nexus.migrate", {"preview_task_id": preview["id"], "confirmed": True})
        job = wait(migration)
        if outcome in {"changed_before_commit", "cancel_waiting"}:
            assert job["error"]["code"] == ("CANCELLED" if outcome == "cancel_waiting" else "MIGRATION_STALE")
            assert events == ["save"] and run.store.read(run.ref) == run.before
            return
        if codex:
            with pytest.raises(WorkbenchError, match="TASK_NOT_FOUND"):
                call("tasks.status", {"id": migration["id"]})
            assert events == ["save", "begin", "refresh", "finish"]
            assert fixture.project._versions(run.store.read(run.ref).project) == []
            _check_reconnection(tasks, host, run, assistant, outcome, messages)
            return
        if outcome in {"success", "refresh_failed"}:
            assert job["status"] == "completed", job
            result = job["result"]
            assert events == ["save", "begin", "refresh", "finish"]
            assert result["status"] == "committed" and result["refreshed"] == (outcome == "success")
            assert result["backup_path"] in messages[-1]
            assert fixture.project._versions(run.store.read(run.ref).project) == []
            assert _migration_status(tasks) == (result if outcome == "success" else {"status": "unavailable"})
        else:
            assert job["status"] == ("cancelled" if outcome == "cancel" else "failed")
            assert events == (["save"] if outcome == "busy" else ["save", "begin", "finish"])
            if outcome != "busy":
                assert messages
            assert run.store.read(run.ref) == run.before
            assert _migration_status(tasks) == {"status": "unavailable"}
    finally:
        tasks.close()
        assert not view.project_opening
