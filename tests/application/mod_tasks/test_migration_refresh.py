# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Cross the queued Qt boundary during a real, local source migration."""

import os
from pathlib import Path
from threading import get_ident
from time import monotonic
from types import SimpleNamespace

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


@pytest.mark.parametrize("outcome", ["success", "codex", "refresh_failed", "modified", "save_failed", "busy", "cancel"])
def test_gui_thread_releases_view_and_never_repeats_a_commit(run, outcome):
    app = QApplication.instance() or QApplication([])
    host = _Window()
    gui_thread = get_ident()
    view = run.ctx
    view.dirty = True
    view.runtime_context = run.request
    view.project_installing = False
    view.project_changed, view.project_installed = host.project, host.installed
    view.variant_changed, view.project_editability_changed = host.variant, host.editability
    events = []
    messages = []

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
        if outcome == "codex":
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
        finish(view_token)
        QTimer.singleShot(0, lambda: on_finished(outcome != "refresh_failed"))
        return True

    view.begin_project_open, view.finish_project_open = begin, finish
    host.context = view
    host.app_runtime = SimpleNamespace(use_cases=run.use_cases, tasks=None)
    host.project_coordinator = SimpleNamespace(refresh_committed_sources=refresh)
    host.save_current_project_async = save
    host.show_message = lambda text, **_: messages.append(text)
    host.foreground_worker = object() if outcome == "busy" else None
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
        if outcome != "codex":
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
            if outcome == "codex" and "begin" in events:
                if "finish" in events:
                    return
                continue
            current = call("tasks.status", {"id": job["id"]})
            if current["status"] != "running":
                return current
        pytest.fail("Migration did not settle")

    try:
        source_id, path = run.pairs[0]
        preview = wait(call("nexus.preview_migration", {"source_id": source_id, "replacement_path": path}))
        if outcome == "save_failed":
            assert preview["status"] == "failed" and events == ["save"]
            assert run.store.read(run.ref) == run.before
            return
        assert preview["status"] == "completed", preview
        if outcome == "modified":
            Path(path).write_bytes(b"changed")
        migration = call("nexus.migrate", {"preview_task_id": preview["id"], "confirmed": True})
        job = wait(migration)
        if outcome == "codex":
            with pytest.raises(WorkbenchError, match="TASK_NOT_FOUND"):
                call("tasks.status", {"id": migration["id"]})
            assert events == ["save", "begin", "refresh", "finish"]
            assert fixture.project._versions(run.store.read(run.ref).project) == []
            return
        if outcome in {"success", "refresh_failed"}:
            assert job["status"] == "completed", job
            result = job["result"]
            assert events == ["save", "begin", "refresh", "finish"]
            assert result["status"] == "committed" and result["refreshed"] == (outcome == "success")
            assert result["backup_path"] in messages[-1]
            assert fixture.project._versions(run.store.read(run.ref).project) == []
        else:
            assert job["status"] == ("cancelled" if outcome == "cancel" else "failed")
            assert events == (["save"] if outcome == "busy" else ["save", "begin", "finish"])
            if outcome != "busy":
                assert messages
            assert run.store.read(run.ref) == run.before
    finally:
        tasks.close()
        assert not view.project_opening
