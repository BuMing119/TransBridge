# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Unified, event-driven task activity surface for the desktop shell."""

from __future__ import annotations

from PyQt6.QtCore import QObject, QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtGui import QShowEvent
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.contracts import JobRef
from transbridge.application.tasks import (
    OwnerRef,
    TaskActionAvailability,
    TaskCenterAction,
    TaskCenterActions,
    TaskCenterItem,
    TaskHistoryNavigationRegistry,
    TaskRecoveryIntentRegistry,
    TaskRetryContext,
    TaskRetryIntentRegistry,
    TaskRuntime,
)
from transbridge.ui.foundation.accessibility import configure_accessible_widget
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.foundation.components.review import style_review_list
from transbridge.ui.foundation.components.status_feedback import ReservedTextButton, StatusFeedback
from transbridge.ui.presentation.task_projection import TaskProjectionBinding


def _activity_label(state) -> str:
    if state.state.value == "completed" and dict(state.progress).get("operation_outcome") == "partial":
        return "部分完成"
    return {
        "queued": "等待开始",
        "running": "运行中",
        "paused": "已暂停",
        "cancelling": "正在停止",
        "cancelled": "已取消",
        "completed": "已完成",
        "failed": "失败",
    }.get(state.state.value, state.state.value)


class TaskCenterPanel(QWidget):
    pause_requested = pyqtSignal(str, int)
    resume_requested = pyqtSignal(str, int)
    cancel_requested = pyqtSignal(str, int)
    action_requested = pyqtSignal(object, object)
    feature_recovery_requested = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        configure_accessible_widget(self, name="任务活动中心", description="查看任务状态和可用控制操作")
        self._states = {}
        self._history_items = {}
        self._error = None
        self._initial_focus_set = False
        root = QVBoxLayout(self)
        self._tabs = QTabWidget()
        ComponentStyle.apply_static(self._tabs, ComponentKind.TABS)
        self._tabs.setAccessibleName("任务分类")
        self._current = QListWidget()
        self._current.setAccessibleName("当前任务")
        self._history = QListWidget()
        self._history.setAccessibleName("任务历史")
        self._recovery = QListWidget()
        self._recovery.setAccessibleName("可恢复任务")
        for task_list in (self._current, self._history, self._recovery):
            style_review_list(task_list)
        self._tabs.addTab(self._current, "当前")
        self._tabs.addTab(self._history, "历史")
        self._tabs.addTab(self._recovery, "恢复")
        root.addWidget(self._tabs)
        self._feature_recovery = QPushButton("查看任务成果与恢复记录…")
        ComponentStyle.apply_static(self._feature_recovery, ComponentKind.BUTTON)
        self._feature_recovery.setToolTip("查看已保存的任务成果，或继续当前版本支持恢复的任务。")
        self._feature_recovery.setAccessibleName("查看任务成果与恢复记录")
        self._feature_recovery.hide()
        self._feature_recovery.setParent(self)
        self._feature_recovery.setEnabled(False)
        self._feature_recovery.clicked.connect(self.feature_recovery_requested)
        footer = QHBoxLayout()
        feedback = StatusFeedback("任务操作与恢复说明", self)
        self._reason = feedback.label
        self._reason.setAccessibleName("任务操作与恢复说明")
        self._reason.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        ComponentStyle.apply_static(self._reason, ComponentKind.NOTIFICATION)
        ComponentStyle.apply_state(self._reason, SemanticState.INFO)
        footer.addWidget(feedback, 1)
        self._selection_actions = QWidget()
        policy = self._selection_actions.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self._selection_actions.setSizePolicy(policy)
        actions = QHBoxLayout(self._selection_actions)
        actions.setContentsMargins(0, 0, 0, 0)
        self._pause = QPushButton("暂停")
        self._resume = QPushButton("继续")
        self._cancel = ReservedTextButton("停止", ("停止", "取消"))
        self._recover = QPushButton("恢复", self)
        self._retry = QPushButton("重试", self)
        self._open_result = QPushButton("打开结果", self)
        self._open_log = QPushButton("查看诊断", self)
        self._pause.setAccessibleName("暂停所选任务")
        self._resume.setAccessibleName("继续所选任务")
        self._cancel.setAccessibleName("停止所选任务")
        self._recover.setAccessibleName("恢复所选任务")
        self._retry.setAccessibleName("重试所选任务")
        self._open_result.setAccessibleName("打开所选任务结果")
        self._open_log.setAccessibleName("查看所选任务诊断")
        for button in self._action_buttons():
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
            button.setEnabled(False)
        self._pause_slot = QStackedWidget()
        self._pause_slot.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._pause_idle = QWidget()
        for page in (self._pause_idle, self._pause, self._resume):
            self._pause_slot.addWidget(page)
        actions.addWidget(self._pause_slot)
        actions.addWidget(self._cancel)
        more = QPushButton("更多…")
        more.setAccessibleName("更多任务操作")
        ComponentStyle.apply_static(more, ComponentKind.BUTTON)
        self._more = QMenu(more)
        more.setMenu(self._more)
        self._more.aboutToShow.connect(self._populate_more)
        self._more_button = more
        actions.addWidget(more)
        ComponentStyle.apply_state(self._cancel, SemanticState.WARNING)
        self._cancel.refresh_width()
        footer.addWidget(self._selection_actions)
        root.addLayout(footer)
        for task_list in (self._current, self._history, self._recovery):
            task_list.itemSelectionChanged.connect(self._update_actions)
        self._tabs.currentChanged.connect(lambda *_: self._update_actions())
        self._pause.clicked.connect(lambda: self._emit_selected(self.pause_requested))
        self._resume.clicked.connect(lambda: self._emit_selected(self.resume_requested))
        self._cancel.clicked.connect(lambda: self._emit_selected(self.cancel_requested))
        self._recover.clicked.connect(lambda: self._emit_action(TaskCenterAction.RECOVER))
        self._retry.clicked.connect(lambda: self._emit_action(TaskCenterAction.RETRY))
        self._open_result.clicked.connect(lambda: self._emit_action(TaskCenterAction.OPEN_RESULT))
        self._open_log.clicked.connect(lambda: self._emit_action(TaskCenterAction.OPEN_LOG))
        self._update_actions()

    def set_feature_recovery_available(self, available: bool) -> None:
        self._feature_recovery.setEnabled(available)
        self._update_actions()

    def _populate_more(self) -> None:
        self._more.clear()
        for button in (self._recover, self._retry, self._open_result, self._open_log, self._feature_recovery):
            if button.isEnabled():
                self._more.addAction(button.text(), button.click)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if self._initial_focus_set:
            return
        self._initial_focus_set = True
        self._tabs.setFocus(Qt.FocusReason.OtherFocusReason)

    def render_activity(self, state) -> None:
        self._states[state.run_id] = state
        item = self._find(self._current, state.run_id)
        if item is None:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, state.run_id)
            self._current.addItem(item)
        item.setText(f"{state.display_context.title}  ·  {_activity_label(state)}")
        item.setToolTip(f"{item.text()}\nRun ID: {state.run_id}")
        self._update_actions()

    def render_history(self, records) -> None:
        records = tuple(records)
        self._history_items = {record.run_id: record for record in records}
        self._render_records(self._history, records)

    def render_recovery(self, records) -> None:
        self._render_records(self._recovery, records)

    def _render_records(self, task_list, records) -> None:
        selected = task_list.selectedItems()
        selected_key = selected[0].data(Qt.ItemDataRole.UserRole).key if selected else None
        with QSignalBlocker(task_list):
            task_list.clear()
            for record in records:
                item = QListWidgetItem(f"{record.display_name}  ·  {record.state_label}", task_list)
                item.setData(Qt.ItemDataRole.UserRole, record)
                item.setToolTip(f"{item.text()}\nRun ID: {record.run_id}\n{record.reason_message or ''}".rstrip())
                if record.key == selected_key:
                    task_list.setCurrentItem(item)
        self._update_actions()

    def show_error(self, message: str) -> None:
        self._error = (getattr(self._selected_state(), "run_id", None), message) if message else None
        self._update_actions()

    def _selected_state(self):
        selected_list = self._tabs.currentWidget()
        selected = selected_list.selectedItems()
        if not selected:
            return None
        value = selected[0].data(Qt.ItemDataRole.UserRole)
        if selected_list is not self._current:
            return value
        state = self._states.get(value)
        if state is not None and state.is_terminal:
            return self._history_items.get(state.run_id, state)
        return state

    def _update_actions(self) -> None:
        state = self._selected_state()
        focus = QApplication.focusWidget()
        available = state.available_actions if state is not None else TaskActionAvailability()
        current_selected = self._tabs.currentWidget() is self._current
        record = isinstance(state, TaskCenterItem)
        actions = (
            (self._pause, current_selected and available.pause),
            (self._resume, current_selected and available.resume),
            (self._cancel, current_selected and (available.stop or available.cancel)),
            (self._recover, record and available.recover),
            (self._retry, record and available.retry),
            (self._open_result, record and available.open_result),
            (self._open_log, record and available.open_log),
        )
        self._retry.setText("重新准备…" if record and state.retry_requires_preparation else "重试")
        stop_label = "取消" if available.cancel and not available.stop else "停止"
        self._cancel.setText(stop_label)
        has_action = any(enabled for _, enabled in actions)
        for button, enabled in actions:
            button.setEnabled(enabled)
            button.setToolTip("")
            button.setAccessibleDescription("")
        self._pause_slot.setCurrentWidget(
            self._pause if self._pause.isEnabled() else self._resume if self._resume.isEnabled() else self._pause_idle
        )
        self._more_button.setEnabled(
            any(
                button.isEnabled()
                for button in (self._recover, self._retry, self._open_result, self._open_log, self._feature_recovery)
            )
        )
        self._selection_actions.setVisible(has_action or self._feature_recovery.isEnabled())
        explanation = "" if has_action else "此任务当前没有可用操作。"
        if state is None:
            status_id = "empty"
            explanation = "请选择任务。"
            for button in self._action_buttons():
                button.setAccessibleDescription(explanation)
        elif isinstance(state, TaskCenterItem):
            status_id = state.source
            explanation = state.reason_message or explanation or f"{state.display_name} · {state.state_label}"
        else:
            title = state.display_context.title
            status_id = state.state.value
            explanation = f"{title} · {_activity_label(state)}" + (f" · {explanation}" if explanation else "")
            stop_detail = f"{stop_label}“{title}”。"
            if available.stop:
                stop_detail += "停止后保留已完成结果。"
            self._cancel.setToolTip(stop_detail)
            self._cancel.setAccessibleDescription(self._cancel.toolTip())
            self._pause.setAccessibleDescription(f"暂停：{title}")
            self._resume.setAccessibleDescription(f"继续：{title}")
        if self._error and self._error[0] != getattr(state, "run_id", None):
            self._error = None
        if self._error:
            status_id, explanation = "error", self._error[1]
        self._reason.setText(explanation)
        self._reason.setAccessibleDescription(explanation)
        self._reason.setProperty("tbStatusId", status_id)
        semantic = SemanticState.ERROR if self._error else SemanticState.INFO
        if self._reason.property("tbSemanticState") != semantic.value:
            ComponentStyle.apply_state(self._reason, semantic)
        self._reason.setVisible(bool(explanation))
        if focus in self._action_buttons() and not focus.isEnabled():
            self._tabs.currentWidget().setFocus(Qt.FocusReason.OtherFocusReason)

    def _emit_action(self, action: TaskCenterAction) -> None:
        state = self._selected_state()
        if isinstance(state, TaskCenterItem):
            self.action_requested.emit(state, action)

    def _action_buttons(self) -> tuple[QPushButton, ...]:
        return (
            self._pause,
            self._resume,
            self._cancel,
            self._recover,
            self._retry,
            self._open_result,
            self._open_log,
        )

    def _emit_selected(self, signal) -> None:
        if self._tabs.currentWidget() is not self._current:
            return
        state = self._selected_state()
        if state is not None and not isinstance(state, TaskCenterItem):
            signal.emit(state.run_id, state.revision)

    @staticmethod
    def _find(widget: QListWidget, run_id: str):
        for index in range(widget.count()):
            item = widget.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == run_id:
                return item
        return None


class TaskCenterController(QObject):
    """Own one TaskRuntime subscription and marshal events onto the GUI thread."""

    activity_changed = pyqtSignal(object)
    navigation_requested = pyqtSignal(object)

    def __init__(self, runtime, runtime_context, panel: TaskCenterPanel, *, parent=None) -> None:
        super().__init__(parent)
        self._runtime = runtime
        self._context = runtime_context
        self._panel = panel
        metadata = dict(runtime_context.metadata)
        self._actor = OwnerRef(
            owner_id=runtime_context.owner_id,
            entrypoint=metadata.get("entrypoint", "gui"),
            project_id=getattr(runtime_context, "project_id", None),
            variant_id=getattr(runtime_context, "variant_id", None),
            session_id=getattr(runtime_context, "session_id", None),
            permissions=frozenset((*runtime_context.permissions, TaskRuntime.MANAGE_PERMISSION)),
        )
        context_ref = metadata.get("context_ref", "")
        context_fingerprint = metadata.get("context_fingerprint", "")
        self._retry_context = (
            TaskRetryContext(self._actor, context_ref, context_fingerprint)
            if context_ref and context_fingerprint
            else None
        )
        self._actions = self._resolve_actions(runtime.use_cases)
        self._binding = TaskProjectionBinding(runtime.tasks, self._actor, self.activity_changed.emit)
        self.activity_changed.connect(self._render_activity)
        panel.pause_requested.connect(lambda run_id, revision: self._control("pause", run_id, revision))
        panel.resume_requested.connect(lambda run_id, revision: self._control("resume", run_id, revision))
        panel.cancel_requested.connect(lambda run_id, revision: self._control("cancel", run_id, revision))
        panel.action_requested.connect(self._execute_action)

    def start(self) -> None:
        self._binding.start()
        self.refresh_catalogs()

    def refresh_catalogs(self) -> None:
        try:
            self._panel.render_history(
                self._actions.list_history(self._actor, retry_context=self._retry_context, limit=100)
            )
            self._panel.render_recovery(self._actions.list_recovery(self._actor))
        except Exception as exc:
            self._panel.show_error(f"任务目录读取失败：{exc}")

    def _render_activity(self, state) -> None:
        self._panel.render_activity(state)
        if state.is_terminal:
            self.refresh_catalogs()

    def close(self) -> None:
        self._binding.close()

    def _control(self, action: str, run_id: str, revision: int) -> None:
        states = {state.run_id: state for state in self._binding.states()}
        state = states.get(run_id)
        if state is None:
            self._panel.show_error("任务已不在当前活动目录中。")
            return
        ref = JobRef(state.job_id, state.owner.owner_id, state.run_id)
        try:
            projection = getattr(self._runtime, "task_projection", None)
            if projection is None:
                # Legacy shell test hosts have no request service; production AppRuntime
                # always supplies the shared application control projection.
                getattr(self._runtime.tasks, action)(ref, self._actor, expected_revision=revision)
            else:
                result = projection.control(ref, self._actor, action, expected_revision=revision)
                if not result.accepted:
                    self._panel.show_error(f"任务操作失败：{result.message}")
        except Exception as exc:
            self._panel.show_error(f"任务操作失败：{exc}")

    def _execute_action(self, selected, action: TaskCenterAction) -> None:
        if not isinstance(selected, TaskCenterItem):
            self._panel.show_error("当前活动尚未提供可验证的历史或恢复记录。")
            return
        error_message = ""
        try:
            result = self._actions.execute(
                selected,
                action,
                self._actor,
                retry_context=self._retry_context,
            )
            if result.navigation is not None:
                self.navigation_requested.emit(result.navigation)
        except Exception as exc:
            error_message = f"任务操作失败：{exc}"
        finally:
            self.refresh_catalogs()
        if error_message:
            self._panel.show_error(error_message)

    @staticmethod
    def _resolve_actions(use_cases) -> TaskCenterActions:
        if "task_center_actions" in use_cases.names():
            return use_cases.resolve("task_center_actions")
        return TaskCenterActions(
            use_cases.resolve("task_history"),
            use_cases.resolve("task_recovery"),
            TaskRetryIntentRegistry(),
            TaskRecoveryIntentRegistry(),
            TaskHistoryNavigationRegistry(),
        )


__all__ = ["TaskCenterController", "TaskCenterPanel"]
