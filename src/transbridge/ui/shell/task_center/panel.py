# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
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

from transbridge.application.assistant_requests.task_controls import AGENT_JOB_TYPE
from transbridge.application.tasks import TaskActionAvailability, TaskCenterAction, TaskCenterItem
from transbridge.application.tasks.activity import has_partial_outcome
from transbridge.ui.foundation.accessibility import configure_accessible_widget
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.foundation.components.review import literal_tooltip, style_review_list
from transbridge.ui.foundation.components.status_feedback import ReservedTextButton, StatusFeedback


def _state_label(value) -> str:
    return {
        "queued": "等待开始",
        "running": "运行中",
        "paused": "已暂停",
        "cancelling": "正在停止",
        "cancelled": "已取消",
        "completed": "已完成",
        "partial": "部分完成",
        "failed": "失败",
    }.get(value, "状态待核实")


def _activity_label(state) -> str:
    label = _state_label("partial" if has_partial_outcome(state.state, state.progress) else state.state.value)
    if state.job_type.startswith("nexus.") and not state.is_terminal:
        progress = dict(state.progress)
        if stage := progress.get("stage"):
            label += f" · {stage}"
            if progress.get("total"):
                label += f" {progress['current']}/{progress['total']}"
    if state.job_type == AGENT_JOB_TYPE:
        progress = dict(state.progress)
        for key, name in (("complete", "完整读取"), ("partial", "部分读取"), ("unread", "未读")):
            if key in progress:
                label += f" · {name} {progress[key]} 条"
    return label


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
        self._pressed_state = None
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
        for button in (self._recover, self._retry, self._open_result, self._open_log):
            button.hide()  # These actions are presented by the More menu only.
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
        for button in (self._pause, self._resume, self._cancel):
            button.pressed.connect(self._capture_selection)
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
        selected = self._selected_state()
        for button in (self._recover, self._retry, self._open_result, self._open_log):
            if button.isEnabled():
                self._more.addAction(
                    button.text(), lambda checked=False, target=button: self._activate(selected, target)
                )
        if self._feature_recovery.isEnabled():
            self._more.addAction(self._feature_recovery.text(), self._feature_recovery.click)

    def _activate(self, selected, button):
        if self._selected_state() != selected or not button.isEnabled():
            self.show_error("所选任务已变化，请重新选择操作。")
            return
        button.click()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if self._initial_focus_set:
            return
        self._initial_focus_set = True
        self._tabs.setFocus(Qt.FocusReason.OtherFocusReason)

    def render_activity(self, state) -> None:
        previous = self._states.get(state.run_id)
        if previous is not None and previous.sequence > state.sequence:
            return
        self._states[state.run_id] = state
        item = self._find(self._current, state.run_id)
        if item is None:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, state.run_id)
            self._current.addItem(item)
        item.setText(f"{state.display_context.title}  ·  {_activity_label(state)}")
        item.setToolTip(literal_tooltip(item.text()))
        self._update_actions()

    def render_history(self, records) -> None:
        records = tuple(records)
        self._history_items = {record.run_id: record for record in records}
        self._render_records(self._history, records)

    def render_recovery(self, records) -> None:
        self._render_records(self._recovery, records)

    def _render_records(self, task_list, records) -> None:
        selected = task_list.selectedItems()
        previous = selected[0].data(Qt.ItemDataRole.UserRole) if selected else None
        vertical = task_list.verticalScrollBar().value()
        horizontal = task_list.horizontalScrollBar().value()
        with QSignalBlocker(task_list):
            task_list.clear()
            for record in records:
                item = QListWidgetItem(self._record_text(record), task_list)
                item.setData(Qt.ItemDataRole.UserRole, record)
                item.setToolTip(literal_tooltip(f"{item.text()}\n{record.reason_message}".rstrip()))
                if previous and (record.key, record.run_id) == (previous.key, previous.run_id):
                    task_list.setCurrentItem(item)
            task_list.doItemsLayout()
            task_list.verticalScrollBar().setValue(vertical)
            task_list.horizontalScrollBar().setValue(horizontal)
        if previous and not task_list.selectedItems() and task_list is self._tabs.currentWidget():
            self.show_error("所选任务记录已不可用。")
            return
        self._update_actions()

    @staticmethod
    def _record_text(record):
        label = record.state_label
        if record.source == "history":
            label = _state_label(label)
        return f"{record.display_name} · {label}"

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
        retry_label = "重新准备…" if record and state.retry_requires_preparation else "重试"
        self._retry.setText("重试失败的文件" if record and state.retry_failed_files else retry_label)
        self._retry.setAccessibleName(self._retry.text())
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
            explanation = state.reason_message or explanation or self._record_text(state)
        else:
            title = state.display_context.title
            status_id = state.state.value
            explanation = f"{title} · {_activity_label(state)}" + (f" · {explanation}" if explanation else "")
            stop_detail = f"{stop_label}“{title}”。"
            if available.stop:
                stop_detail += "停止后请核对已处理的内容。"
            self._cancel.setToolTip(literal_tooltip(stop_detail))
            self._cancel.setAccessibleDescription(stop_detail)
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

    def _capture_selection(self):
        self._pressed_state = self._selected_state()

    def _emit_selected(self, signal) -> None:
        pressed, self._pressed_state = self._pressed_state, None
        if self._tabs.currentWidget() is not self._current:
            return
        state = self._selected_state()
        if pressed is not None and state != pressed:
            self.show_error("任务状态已变化，请核对后再操作。")
        elif state is not None and not isinstance(state, TaskCenterItem):
            signal.emit(state.run_id, state.revision)

    @staticmethod
    def _find(widget: QListWidget, run_id: str):
        for index in range(widget.count()):
            item = widget.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == run_id:
                return item
        return None
