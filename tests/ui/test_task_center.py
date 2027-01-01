from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDockWidget, QMainWindow, QWidget
import pytest

from transbridge.application.contracts import JobRef
from transbridge.application.tasks import (
    JobCapabilities,
    JobSpec,
    JobState,
    OwnerRef,
    RuntimeTaskProjection,
    TaskActionAvailability,
    TaskCenterAction,
    TaskCenterActionResult,
    TaskCenterItem,
    TaskNavigationIntent,
    TaskRuntime,
    activity_from_snapshot,
)
from transbridge.bootstrap.runtime import UseCaseRegistry
from transbridge.ui.shell import intent_composition as intent_composition_module
from transbridge.ui.shell.intent_composition import ShellIntentComposition
from transbridge.ui.shell.overlay_geometry import workspace_overlay_rect
from transbridge.ui.shell.task_center import TaskCenterController, TaskCenterPanel


class _Ids:
    def __init__(self):
        self.value = 0

    def new_id(self):
        self.value += 1
        return f"task-{self.value}"


class _Clock:
    def __init__(self):
        self.value = datetime(2026, 8, 24, tzinfo=UTC)

    def now(self):
        self.value += timedelta(microseconds=1)
        return self.value


class _Catalog:
    def list(self, _actor, **_kwargs):
        return ()


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def test_task_center_tracks_runtime_events_and_only_enables_real_actions(qapp):
    tasks = TaskRuntime(id_generator=_Ids(), clock=_Clock())
    use_cases = UseCaseRegistry({"task_history": _Catalog(), "task_recovery": _Catalog()})
    runtime = SimpleNamespace(tasks=tasks, use_cases=use_cases)
    context = SimpleNamespace(
        owner_id="gui-owner",
        metadata=(("entrypoint", "gui"),),
        permissions=frozenset({"gui"}),
    )
    panel = TaskCenterPanel()
    panel.resize(420, 340)
    panel.show()
    qapp.processEvents()
    assert panel._selection_actions.isHidden()
    assert all(button.isHidden() for button in (panel._recover, panel._retry, panel._open_result, panel._open_log))
    assert panel._tabs.property("tbComponentKind") == "tabs"
    assert panel.accessibleName() == "任务活动中心"
    assert all(button.accessibleName() for button in (panel._pause, panel._resume, panel._cancel))
    controller = TaskCenterController(runtime, context, panel)
    controller.start()
    owner = OwnerRef("feature-owner", "ui.ai-translator")
    ref = tasks.submit(
        JobSpec(
            "ai-translation",
            "project:one",
            "fingerprint",
            "AI 翻译",
            capabilities=JobCapabilities(supports_pause=True, supports_resume=True),
        ),
        owner,
    ).ref
    tasks.start(ref, owner)
    qapp.processEvents()

    assert panel._current.count() == 1
    panel._current.setCurrentRow(0)
    panel._current.clearSelection()
    assert panel._current.currentRow() == 0 and panel._selection_actions.isHidden()
    assert "请选择任务" in panel._reason.message
    panel._current.setCurrentRow(0)
    assert panel._pause.isVisible() and panel._cancel.isVisible() and panel._resume.isHidden()
    assert panel._reason.message == "AI 翻译 · 运行中"
    assert panel._pause.isEnabled()
    assert panel._cancel.isEnabled()
    assert not panel._resume.isEnabled()
    assert not any(button.isEnabled() for button in (panel._recover, panel._retry, panel._open_result, panel._open_log))

    for index in (1, 2):
        panel._tabs.setCurrentIndex(index)
        assert not any(button.isEnabled() for button in (panel._pause, panel._resume, panel._cancel))
        # Neither a click nor a delayed action may target the hidden current selection.
        panel._cancel.click()
        panel._emit_selected(panel.cancel_requested)
        panel._emit_selected(panel.pause_requested)
        qapp.processEvents()
    panel._tabs.setCurrentIndex(0)
    assert panel._pause.isEnabled()
    assert panel._cancel.isEnabled()
    assert not panel._resume.isEnabled()

    pause_slot = (panel._pause.mapTo(panel, QPoint()), panel._pause.size())
    stop_slot = panel._cancel.geometry()
    viewport = panel._current.viewport().geometry()
    panel._pause.setFocus()
    QTest.keyClick(panel._pause, Qt.Key.Key_Space)
    qapp.processEvents()
    assert not panel._pause.isEnabled()
    assert panel._resume.isEnabled()
    assert panel._resume.isVisible() and panel._pause.isHidden() and panel._current.hasFocus()
    assert (panel._resume.mapTo(panel, QPoint()), panel._resume.size()) == pause_slot
    assert panel._cancel.geometry() == stop_slot
    assert panel._current.viewport().geometry() == viewport
    controller.close()
    panel.close()


def test_task_center_and_assistant_use_the_same_revision_checked_controls(qapp):
    from transbridge.application.contracts import RequestContext
    from transbridge.smart_assistant.tools.task_control import control_tasks
    from transbridge.smart_assistant.tools.task_manager import TaskManager

    TaskManager.reset()
    manager = TaskManager()
    projection = RuntimeTaskProjection(manager.runtime)
    manager.bind_runtime(manager.runtime, projection=projection)
    use_cases = UseCaseRegistry({"task_history": _Catalog(), "task_recovery": _Catalog()})
    panel = TaskCenterPanel()
    runtime = SimpleNamespace(tasks=manager.runtime, use_cases=use_cases, task_projection=projection)
    caller = RequestContext("owner", session_id="session")
    controller = TaskCenterController(runtime, caller, panel)
    controller.start()
    try:
        metadata = {"owner_id": caller.owner_id, "session_id": caller.session_id}
        first = manager.register(metadata=metadata)
        second = manager.register(metadata=metadata)
        qapp.processEvents()
        panel._current.setCurrentItem(panel._find(panel._current, manager.get_status(first)["run_id"]))
        for button, action, state in (
            (panel._pause, "pause", "paused"),
            (panel._resume, "resume", "running"),
            (panel._cancel, "stop", "cancelled"),
        ):
            assert button.isEnabled()
            button.click()
            result = control_tasks({"task_id": second, "action": action}, caller, manager)
            assert result.success, result.message
            qapp.processEvents()
            assert manager.get_status(first)["status"] == result.data["status"] == state
    finally:
        controller.close()
        TaskManager.reset()
        panel.close()


def test_same_named_agent_jobs_control_only_selected_run_and_keep_live_names_private(qapp):
    from transbridge.application.contracts import RequestContext
    from transbridge.application.tasks.projection import job_snapshot_to_public_dict
    from transbridge.smart_assistant.agents.agent_task_runtime import AgentTaskRuntime

    tasks = TaskRuntime(id_generator=_Ids(), clock=_Clock())
    context = RequestContext("owner", session_id="session")
    projection = RuntimeTaskProjection(tasks)
    runtime = SimpleNamespace(
        tasks=tasks,
        task_projection=projection,
        use_cases=UseCaseRegistry({"task_history": _Catalog(), "task_recovery": _Catalog()}),
    )
    agents = AgentTaskRuntime(tasks, context)
    goal = "检查同伴称呼"
    first, second = [agents.reserve("request", 1, key, goal) for key in ("first", "second")]
    panel = TaskCenterPanel()
    panel.resize(420, 340)
    panel.show()
    controller = TaskCenterController(runtime, context, panel)
    controller.start()
    try:
        for handle in (first, second):
            snapshot = tasks.start(handle.ref, handle.owner)
            assert goal not in str(job_snapshot_to_public_dict(snapshot))
        item = panel._find(panel._current, second.run_id)
        panel._current.setCurrentItem(item)
        qapp.processEvents()
        second.progress(complete=80, partial=5, unread=35, total=120)
        assert goal in item.text() and second.run_id not in item.toolTip()
        QTest.mousePress(panel._cancel, Qt.MouseButton.LeftButton)
        panel._current.setCurrentItem(panel._find(panel._current, first.run_id))
        QTest.mouseRelease(panel._cancel, Qt.MouseButton.LeftButton)
        assert all(tasks.get(handle.ref, handle.owner).state is JobState.RUNNING for handle in (first, second))
        panel._current.setCurrentItem(item)
        assert "完整读取 80 条" in item.text() and "部分读取 5 条" in item.text() and "未读 35 条" in item.text()
        assert "%" not in item.text() and "已完成" not in item.text()
        for button, expected in (
            (panel._pause, JobState.PAUSED),
            (panel._resume, JobState.RUNNING),
            (panel._cancel, JobState.CANCELLING),
        ):
            button.setFocus()
            QTest.keyClick(button, Qt.Key.Key_Space)
            qapp.processEvents()
            assert panel._current.hasFocus() and panel._current.currentItem() is item
            assert tasks.get(second.ref, second.owner).state is expected
            assert tasks.get(first.ref, first.owner).state is JobState.RUNNING
    finally:
        controller.close()
        panel.close()
        for handle in (first, second):
            if tasks.get(handle.ref, handle.owner).state is JobState.RUNNING:
                tasks.cancel(handle.ref, handle.owner)
            tasks.finish_cancelled(handle.ref, handle.owner)
        tasks.close()


def test_current_task_cancel_only_and_busy_transitions_keep_the_selected_scope(qapp):
    tasks = TaskRuntime(id_generator=_Ids(), clock=_Clock())
    owner = OwnerRef("tester", "gui")
    title = "本地化工作任务" * 36 + "最终批次"
    ref = tasks.submit(JobSpec("translate", "project:one", "fingerprint", title), owner).ref
    running = activity_from_snapshot(tasks.start(ref, owner))
    panel = TaskCenterPanel()
    panel.setStyleSheet("QWidget { font-size: 14pt; }")
    panel.resize(420, 340)
    panel.show()
    calls = []
    panel.cancel_requested.connect(lambda *args: calls.append(args))
    try:
        panel.render_activity(replace(running, available_actions=TaskActionAvailability(cancel=True)))
        panel._current.setCurrentRow(0)
        qapp.processEvents()
        item = panel._current.item(0)
        assert (
            title in item.toolTip() and panel._current.visualItemRect(item).width() == panel._current.viewport().width()
        )
        assert panel._cancel.text() == "取消" and title in panel._cancel.accessibleDescription()
        assert panel._cancel.accessibleName() == "停止所选任务"
        panel._cancel.setFocus()
        QTest.keyClick(panel._cancel, Qt.Key.Key_Space)
        assert calls == [(running.run_id, running.revision)]
        panel.render_activity(replace(running, state=JobState.CANCELLING, available_actions=TaskActionAvailability()))
        assert panel._selection_actions.isHidden() and panel._current.hasFocus()
        assert panel._cancel.accessibleName() == "停止所选任务"
        assert panel._current.selectedItems() == [item] and "正在停止" in item.text()
        panel._cancel.click()
        assert len(calls) == 1
    finally:
        panel.close()


class _TaskCenterActions:
    def __init__(self) -> None:
        all_history_actions = TaskActionAvailability(retry=True, open_result=True, open_log=True)
        self.history = (TaskCenterItem("history", "run-old", "run-old", "旧任务", "failed", 7, all_history_actions),)
        self.recovery = (
            TaskCenterItem(
                "recovery",
                "checkpoint-one",
                "run-checkpoint",
                "可恢复任务",
                "可恢复",
                3,
                TaskActionAvailability(recover=True),
            ),
        )
        self.executed = []

    def list_history(self, _actor, *, retry_context, limit):
        assert retry_context is not None
        assert limit == 100
        return self.history

    def list_recovery(self, _actor):
        return self.recovery

    def execute(self, item, action, _actor, *, retry_context):
        assert retry_context is not None
        self.executed.append((item.key, action))
        if action in {TaskCenterAction.OPEN_RESULT, TaskCenterAction.OPEN_LOG}:
            return TaskCenterActionResult(navigation=TaskNavigationIntent(f"task.{action.value}"))
        return TaskCenterActionResult(job_ref=JobRef(f"new-{action.value}", "gui-owner", f"new-{action.value}"))


def test_task_center_renders_and_routes_only_catalog_available_actions(qapp) -> None:
    tasks = TaskRuntime(id_generator=_Ids(), clock=_Clock())
    actions = _TaskCenterActions()
    use_cases = UseCaseRegistry({
        "task_history": _Catalog(),
        "task_recovery": _Catalog(),
        "task_center_actions": actions,
    })
    runtime = SimpleNamespace(tasks=tasks, use_cases=use_cases)
    context = SimpleNamespace(
        owner_id="gui-owner",
        project_id="project-one",
        variant_id=None,
        session_id="session-one",
        metadata=(
            ("entrypoint", "gui"),
            ("context_ref", "project:project-one"),
            ("context_fingerprint", "fingerprint-one"),
        ),
        permissions=frozenset({"gui"}),
    )
    panel = TaskCenterPanel()
    controller = TaskCenterController(runtime, context, panel)
    navigations = []
    controller.navigation_requested.connect(navigations.append)
    controller.start()

    panel._tabs.setCurrentWidget(panel._history)
    panel._history.setCurrentRow(0)
    assert not any(button.isEnabled() for button in (panel._pause, panel._resume, panel._cancel, panel._recover))
    assert all(button.isEnabled() for button in (panel._retry, panel._open_result, panel._open_log))
    record = actions.history[0]
    assert panel._reason.message == f"{record.display_name} · 失败"
    assert record.run_id not in panel._history.item(0).toolTip()
    reason = "输出文件不存在，请重新执行任务。"
    updated = replace(actions.history[0], reason_message=reason, display_name="历史翻译任务" * 100)
    panel.render_history((updated,))
    assert panel._history.selectedItems() == [panel._history.item(0)]
    assert updated.display_name in panel._history.item(0).toolTip()
    assert reason in panel._history.item(0).toolTip()
    assert panel._reason.message == reason
    assert not panel._reason.isHidden()

    panel._open_result.click()
    qapp.processEvents()
    assert actions.executed[-1] == ("run-old", TaskCenterAction.OPEN_RESULT)
    assert navigations[-1] == TaskNavigationIntent("task.open_result")

    panel._tabs.setCurrentWidget(panel._recovery)
    panel._recovery.setCurrentRow(0)
    assert panel._recover.isEnabled()
    assert not any(button.isEnabled() for button in (panel._retry, panel._open_result, panel._open_log))
    panel._recover.click()
    qapp.processEvents()
    assert actions.executed[-1] == ("checkpoint-one", TaskCenterAction.RECOVER)
    panel.render_recovery((
        replace(actions.recovery[0], available_actions=TaskActionAvailability(), reason_message=reason),
    ))
    assert panel._selection_actions.isHidden() and panel._reason.message == reason
    controller.close()


def test_history_refresh_keeps_valid_selection_and_never_redirects_old_menu_actions(qapp):
    panel = TaskCenterPanel()
    panel.resize(420, 340)
    panel.show()
    calls = []
    panel.action_requested.connect(lambda *args: calls.append(args))
    template = _TaskCenterActions().history[0]
    records = [replace(template, key=f"key-{i}", run_id=f"run-{i}") for i in range(60)]
    try:
        panel._tabs.setCurrentWidget(panel._history)
        panel.render_history(records)
        qapp.processEvents()
        panel._history.setCurrentRow(30)
        bar = panel._history.verticalScrollBar()
        bar.setValue(25)
        position = bar.value()
        panel._populate_more()
        stale = panel._more.actions()[0]
        records[30] = replace(records[30], revision=8)
        panel.render_history(records)
        assert panel._selected_state() == records[30] and bar.value() == position
        stale.trigger()
        assert not calls and "变化" in panel._reason.message
        panel.render_history(records[:30] + records[31:])
        assert not panel._history.selectedItems() and "不可用" in panel._reason.message
        panel._retry.click()
        assert not calls
    finally:
        panel.close()


class _TaskPanelStub(QWidget):
    pass


class _SignalStub:
    def __init__(self) -> None:
        self.callbacks = []

    def connect(self, callback) -> None:
        self.callbacks.append(callback)


class _TaskControllerStub:
    instances = []

    def __init__(self, runtime, runtime_context, panel, *, parent=None):
        self.runtime = runtime
        self.runtime_context = runtime_context
        self.panel = panel
        self.parent = parent
        self.starts = 0
        self.refreshes = 0
        self.navigation_requested = _SignalStub()
        self.__class__.instances.append(self)

    def start(self) -> None:
        self.starts += 1

    def refresh_catalogs(self) -> None:
        self.refreshes += 1


def test_task_center_is_reused_as_overlay_without_resizing_main_content(qapp, monkeypatch) -> None:
    _TaskControllerStub.instances.clear()
    monkeypatch.setattr(intent_composition_module, "TaskCenterPanel", _TaskPanelStub)
    monkeypatch.setattr(intent_composition_module, "TaskCenterController", _TaskControllerStub)
    host = QMainWindow()
    host.app_runtime = object()
    host.runtime_context = object()
    central = QWidget()
    host.setCentralWidget(central)
    host.resize(1280, 720)
    host.show()
    qapp.processEvents()
    central_geometry = central.geometry()

    composition = ShellIntentComposition.__new__(ShellIntentComposition)
    composition._host = host
    composition._task_dock = None
    composition._task_center = None
    composition._task_overlay_host_geometry = None
    composition._show_task_center()
    qapp.processEvents()

    dock = composition._task_dock
    controller = composition._task_center
    assert dock.parent() is host
    assert dock.isFloating()
    assert dock.windowFlags() & Qt.WindowType.Window
    assert dock.allowedAreas() == Qt.DockWidgetArea.NoDockWidgetArea
    assert dock.features() == QDockWidget.DockWidgetFeature.DockWidgetClosable
    assert host.dockWidgetArea(dock) == Qt.DockWidgetArea.NoDockWidgetArea
    assert central.geometry() == central_geometry
    assert dock.size() == workspace_overlay_rect(host.rect()).size()
    assert controller.starts == 1

    dock.close()
    qapp.processEvents()
    assert not dock.isVisible()
    composition._show_task_center()
    qapp.processEvents()
    assert composition._task_dock is dock
    assert dock.isVisible()
    assert controller.refreshes == 1
    assert central.geometry() == central_geometry

    dock.hide()
    host.resize(1600, 900)
    qapp.processEvents()
    resized_central_geometry = central.geometry()
    composition._show_task_center()
    qapp.processEvents()
    assert dock.size() == workspace_overlay_rect(host.rect()).size()
    assert central.geometry() == resized_central_geometry

    dock.close()
    dock.deleteLater()
    host.close()
