# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Wait for background activity without replaying navigation or following a changed target."""

import os
from threading import Event
from uuid import uuid4

import pytest

from tests.integration.workbench_api.test_codex_workflow import desktop as desktop_fixture
from tests.integration.workbench_api.test_window_isolation import _action, _edit, _ready
from tests.integration.workbench_api.test_workbench_scripts import run_script
from transbridge import sdk as tb
from transbridge.application.mod_tasks.types import TaskError
from transbridge.ui.coordinators import codex_workspace, workbench_connection, workbench_navigation
from transbridge.ui.workbench.external_control.navigation import Navigation

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows desktop connection")]
desktop = desktop_fixture


@pytest.fixture(autouse=True)
def isolate_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(codex_workspace, "location_directory", lambda: tmp_path / "locations")


@pytest.mark.parametrize("outcome", ["resume", "cancel", "different-source", "timeout"])
def test_variant_waits_for_running_save_but_never_leaves_a_delayed_command(desktop, monkeypatch, outcome):
    qt, window, transport = desktop
    dispatch = window.context.mod_tasks.dispatch
    first, second = window.context.slots
    waiting, release = Event(), Event()
    save = window._save_current_project
    idle = workbench_connection.navigation_idle

    def blocked_save():
        assert release.wait(5)
        return save()

    def observe(host):
        ready = idle(host)
        if not ready:
            waiting.set()
        return ready

    monkeypatch.setattr(window, "_save_current_project", blocked_save)
    monkeypatch.setattr(workbench_connection, "navigation_idle", observe)
    if outcome == "timeout":
        monkeypatch.setattr(workbench_navigation, "_ADMISSION_TIMEOUT", 0.6)

    def script():
        with transport.connect(transport.launch_id) as client:
            state = _ready(client)
            assert state.source_key == first
            _edit(client, state, "Keep this edit")
            dirty = _ready(client)
            assert dirty.dirty
            _action(client, dirty, "project.switch_variant", variant_id=dirty.variant_id)
            unchanged = _ready(client)
            assert unchanged.dirty and unchanged.target_id == dirty.target_id
            try:
                assert dispatch.call(lambda: window.save_current_project_async(automatic=True), lambda: None)
                tasks = client.ops.tasks
                task = tasks.start(
                    "project.create_variant",
                    {"name": "Review", "copy_active": True},
                    operation_id="create-review",
                    expected_target=dirty.target_id,
                )
                assert waiting.wait(3)
                if outcome != "timeout":
                    assert tasks.status(task.id).status == "running"
                if outcome == "cancel":
                    tasks.cancel(task.id)
                    assert task.wait().status == "cancelled"
                elif outcome == "different-source":
                    dispatch.call(lambda: window.context.activate_slot(second), lambda: None)
                    with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                        task.wait()
                elif outcome == "timeout":
                    with pytest.raises(tb.WorkbenchError, match="BUSY"):
                        task.wait()
            finally:
                release.set()
            if outcome == "resume":
                assert task.wait().status == "completed"
                assert _ready(client).variant == "Review"

    run_script(qt, script)
    assert len(window.context.project_variants) == (2 if outcome == "resume" else 1)


def test_prior_save_authorization_does_not_cover_new_edits_while_waiting(desktop, monkeypatch):
    qt, window, transport = desktop
    dispatch = window.context.mod_tasks.dispatch
    waiting, release = Event(), Event()
    idle = workbench_connection.navigation_idle

    def observe(host):
        ready = idle(host)
        if not ready:
            waiting.set()
        return ready

    monkeypatch.setattr(workbench_connection, "navigation_idle", observe)

    def start_worker():
        return window.start_foreground_task(lambda: release.wait(5), message="Waiting", disable_workbench=False)

    def script():
        with transport.connect(transport.launch_id) as client:
            state = _ready(client)
            assert dispatch.call(start_worker, lambda: None)
            try:
                task = client.ops.tasks.start(
                    "project.create_variant",
                    {"name": "Review", "save_current": True},
                    operation_id="new-version",
                    expected_target=state.target_id,
                )
                assert waiting.wait(3)
                _edit(client, state, "Changed during wait")
            finally:
                release.set()
            with pytest.raises(tb.WorkbenchError, match="DIRTY_PROJECT"):
                task.wait()
            current = _ready(client)
            assert current.dirty and current.target_id == state.target_id

    run_script(qt, script)
    assert len(window.context.project_variants) == 1


def test_switch_source_waits_for_filter_installation(desktop, monkeypatch):
    qt, window, transport = desktop
    first, second = window.context.slots
    check = Navigation.check_idle
    pending = Event()

    def check_after_page(self):
        if not pending.is_set():
            pending.set()
            raise tb.WorkbenchError("QUERY_PENDING", retryable=True)
        check(self)

    monkeypatch.setattr(Navigation, "check_idle", check_after_page)

    def script():
        with transport.connect(transport.launch_id) as client:
            before = _ready(client)
            assert before.source_key == first
            receipt = _action(client, before, "project.switch", key=second)
            after = _ready(client)
            assert pending.is_set() and receipt.result.key == after.source_key == second
            assert after.target_id != before.target_id

    run_script(qt, script)


def test_busy_after_admission_never_replays_the_callback():
    committed = []

    class Dispatch:
        busy = True

        def call(self, attempt, check):
            check()
            if self.busy:
                self.busy = False
                raise tb.WorkbenchError("BUSY", retryable=True)
            return attempt()

    def uncertain():
        committed.append("review")
        raise tb.WorkbenchError("BUSY", retryable=True)

    with pytest.raises(TaskError) as error:
        workbench_navigation.admit_on_window(Dispatch(), lambda: None, Event(), uncertain)
    assert error.value.code == "BUSY" and committed == ["review"]


def test_navigation_reports_project_facts_without_desktop_instructions(desktop, monkeypatch):
    qt, window, transport = desktop

    def script():
        with transport.connect(transport.launch_id) as client:
            original = _ready(client)
            with pytest.raises(tb.WorkbenchError, match="PROJECT_NOT_FOUND") as missing:
                _action(client, original, "project.open", project_id=uuid4().hex)
            assert "目标工程" in missing.value.message and "请" not in missing.value.message
            with pytest.raises(tb.WorkbenchError, match="PROJECT_NAME_") as duplicate:
                _action(client, _ready(client), "project.create", name=original.project)
            assert "同名工程" in duplicate.value.message and "请" not in duplicate.value.message
            state = _ready(client)
            _edit(client, state, "Preserve draft")
            with pytest.raises(tb.WorkbenchError, match="SAVE_FAILED") as failed:
                _action(client, _ready(client), "project.create_variant", name="Review", save_current=True)
            assert "未执行切换" in failed.value.message and "请" not in failed.value.message
            assert _ready(client).dirty

    def failed_save(*, on_finished):
        on_finished(False)
        return True

    monkeypatch.setattr(window, "save_current_project_async", failed_save)
    run_script(qt, script)


def test_committed_variant_is_reported_even_if_view_cannot_load(desktop, monkeypatch):
    qt, window, transport = desktop
    monkeypatch.setattr(window.project_coordinator, "refresh_created_project", lambda *args, **kwargs: False)

    def script():
        with transport.connect(transport.launch_id) as client:
            with pytest.raises(tb.WorkbenchError, match="PROJECT_VIEW_REFRESH_PENDING") as failed:
                _action(client, _ready(client), "project.create_variant", name="Review")
            assert "翻译版本已创建" in failed.value.message and "请" not in failed.value.message

    run_script(qt, script)
