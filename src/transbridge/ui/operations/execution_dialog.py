# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Retained operation results and asynchronous execution controls."""

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QDialogButtonBox, QLabel, QPlainTextEdit, QProgressBar, QStackedWidget, QToolButton

from transbridge.application.tasks import TransitionError
from transbridge.ui.foundation.accessibility import update_accessible_state
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, ElidedLabel, SemanticState
from transbridge.ui.foundation.components.review import style_readonly_field

from .execution_result import execution_receipt
from .fomod_result import stage_label
from .plan_dialog import OperationPlanDialog
from .preflight_view import PreflightCheckStatus
from .write_actions import add_package_action


class ExecutionPlanDialog(OperationPlanDialog):
    execution_result_changed = pyqtSignal(object, object)
    execution_finished = pyqtSignal()
    execution_status_changed = pyqtSignal(str, str)
    requires_async_preflight = True
    operation_label = "写回"
    show_transfer_counts = True
    show_plan_summary = True

    def __init__(self, plan, parent=None):
        self._execution_running = False
        self._preflight_running = False
        super().__init__(plan, parent)
        self._close_button = self.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Cancel)
        self._close_button.setText("取消")
        self._checks.setAccessibleName(f"{self.operation_label}状态")
        self._checks_scroll.setAccessibleName(f"{self.operation_label}结果")
        self._checks.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self._checks_scroll.setFixedHeight(180)
        self._details_button = QToolButton(self)
        ComponentStyle.apply_static(self._details_button, ComponentKind.BUTTON)
        self._details_button.setText("查看条目与技术详情")
        self._details_button.setCheckable(True)
        self._details_button.setAccessibleName("展开或收起条目与技术详情")
        self._details = QPlainTextEdit(self)
        style_readonly_field(self._details)
        self._details.setFixedHeight(160)
        self._details.setAccessibleName("条目与技术详情")
        self._details_button.toggled.connect(self._details.setVisible)
        self._progress = QProgressBar(self)
        ComponentStyle.apply_static(self._progress, ComponentKind.PROGRESS)
        self._progress.setAccessibleName(f"{self.operation_label}进度")
        for widget in (self._details_button, self._details, self._progress):
            self.layout().insertWidget(self.layout().count() - 1, widget)
            widget.hide()
        self.execution_result_changed.connect(self.render_execution, Qt.ConnectionType.QueuedConnection)

    def render_plan(self, plan):
        super().render_plan(plan)
        self._summary.setVisible(self.show_plan_summary)
        self._summary_scroll.setVisible(self.show_plan_summary)
        if hasattr(self, "_details"):
            self._clear_details()
            self._progress.hide()

    def _clear_details(self):
        self._details_button.setChecked(False)
        self._details_button.hide()
        self._details.hide()
        self._details.clear()

    def set_preflight_running(self, running):
        self._preflight_running = running
        if running:
            self._preflight = None
            self._clear_details()
            self._progress.setRange(0, 0)
            self._set_status("正在检查文件与输出位置，请稍候…", "checking", SemanticState.INFO)
        self._sync_controls()

    def render_preflight(self, result):
        super().render_preflight(result)
        self._sync_controls()

    def _sync_controls(self):
        busy = self._execution_running or self._preflight_running
        self._fields_group.setEnabled(not busy)
        self._preflight_button.setEnabled(not busy)
        self._edit_button.setEnabled(not busy)
        self._close_button.setEnabled(not self._execution_running)
        self._confirm_button.setEnabled(
            not busy
            and self._preflight is not None
            and self._preflight.ready
            and self._preflight.confirmation_token is not None
        )
        self._progress.setVisible(busy)

    def set_execution_running(self, running):
        self._execution_running = running
        self._preflight = None
        for editor in self._field_edits.values():
            editor.setEnabled(False)
        self._sync_controls()
        if running:
            self._clear_details()
            self._progress.setRange(0, 0)
            text = f"正在{self.operation_label}，请稍候…"
            self._set_status(text, "running", SemanticState.INFO)
            self.execution_status_changed.emit("running", text)

    def render_preflight_error(self, message):
        self._preflight = None
        self._confirm_button.setEnabled(False)
        self._set_status(message, "failed", SemanticState.ERROR)
        self.execution_status_changed.emit("waiting", f"尚未开始：{message}")

    def render_execution(self, activity, result):
        if not self._execution_running or not activity.is_terminal:
            return
        self.set_execution_running(False)
        self._close_button.setText("关闭")
        receipt = execution_receipt(
            activity,
            result,
            label=self.operation_label,
            is_batch=self._plan.is_batch,
            show_transfer_counts=self.show_transfer_counts,
        )
        semantic = {"completed": SemanticState.SUCCESS, "failed": SemanticState.ERROR}.get(
            receipt.status, SemanticState.WARNING
        )
        self._summary.hide()
        self._summary_scroll.hide()
        self._details.setPlainText(receipt.details)
        self._details_button.show()
        self._set_status(receipt.text, receipt.status, semantic)
        if receipt.status == "completed":
            self._progress.setRange(0, 100)
            self._progress.setValue(100)
            self._progress.show()
        self.execution_status_changed.emit(receipt.status, receipt.text)
        self.execution_finished.emit()

    def _set_status(self, text, status, semantic):
        self._checks.setText(text)
        self._checks.setProperty("tbStatusId", status)
        update_accessible_state(self._checks, text)
        ComponentStyle.apply_state(self._checks, semantic)
        self._checks_scroll.verticalScrollBar().setValue(0)

    def _request_preflight(self):
        if not self._execution_running and not self._preflight_running:
            super()._request_preflight()

    def _return_to_edit(self):
        if not self._execution_running and not self._preflight_running:
            super()._return_to_edit()

    def _confirm(self):
        if not self._execution_running and not self._preflight_running:
            super()._confirm()

    def done(self, result):
        if not self._execution_running:
            super().done(result)

    def closeEvent(self, event):  # noqa: N802 - Qt override
        if self._execution_running:
            event.ignore()
        else:
            super().closeEvent(event)


class FomodPlanDialog(ExecutionPlanDialog):
    operation_label = "翻译"
    review_ready = pyqtSignal(object)
    report_available = pyqtSignal(object, str)

    def __init__(self, plan, _context=None, parent=None, *, take_review=None):
        if not plan.editable_fields:
            self.operation_label = "读取安装包"
        self._embedded = isinstance(parent, QStackedWidget)
        super().__init__(plan, parent)
        self._handoff = None
        self._action_context = None
        self._take_review = take_review
        self._auto_confirm = False
        self._details_button.setText("查看详情")
        self._details_button.setAccessibleName("查看详情")
        if self._embedded:
            self.setWindowFlags(Qt.WindowType.Widget)
            self.setMinimumWidth(0)
            self.layout().setContentsMargins(0, 0, 0, 0)
            self._summary_scroll.hide()
            self._fields_group.hide()
            self._checks_scroll.setMinimumHeight(44)
            self._checks_scroll.setMaximumHeight(115)
            self._checks.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._heading = QLabel("正在检查文件")
            self._heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._heading.setProperty("tbStartPanelHeading", True)
            self.layout().insertStretch(0, 1)
            self.layout().insertWidget(1, self._heading)
            self._source_name = ElidedLabel()
            self._source_name.setProperty("tbSecondary", True)
            self._source_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.layout().insertWidget(2, self._source_name)
            self._progress.setMaximumHeight(9)
            self._progress.setTextVisible(False)
            self.layout().insertStretch(self.layout().count() - 1, 1)
            self._edit_button.hide()
            self._confirm_button.hide()
            self._preflight_button.hide()
            self._close_button.setText("返回")
            label = "取消翻译" if plan.editable_fields else "取消预览"
            self._stop = self.findChild(QDialogButtonBox).addButton(label, QDialogButtonBox.ButtonRole.ActionRole)
            ComponentStyle.apply_static(self._stop, ComponentKind.BUTTON)
            self._stop.setAutoDefault(False)
            self._stop.hide()
            self._stop.clicked.connect(self._cancel_task)
            parent.addWidget(self)
            parent.setCurrentWidget(self)

    def set_archive_name(self, name):
        if self._embedded:
            self._source_name.set_full_text(name)

    def render_plan(self, plan):
        super().render_plan(plan)
        if self._embedded:
            self._summary_scroll.hide()
            self._fields_group.hide()
            self._fields_group.setTitle("")
            if field := self._field_edits.get("overwrite_confirmed"):
                field.setText("先备份，再替换已有文件")
                self._field_edits["output_archive"].textEdited.connect(lambda: field.setChecked(False))

    def render_preflight(self, result):
        super().render_preflight(result)
        if not self._embedded:
            return
        blocked = not result.ready
        issues = [item for item in result.checks if item.status is not PreflightCheckStatus.PASSED]
        overwrite = any(item.check_id == "FOMOD_OVERWRITE_CONFIRMATION_REQUIRED" for item in issues)
        if overwrite:
            issues = [item for item in issues if item.check_id != "OVERWRITE"]
        only_overwrite = overwrite and len(issues) == 1
        self._heading.show()
        self._heading.setText("已有同名文件" if only_overwrite else "请检查文件" if blocked else "确认保存位置")
        if issues:
            self._checks.setText("\n".join(item.reason or item.label for item in issues))
            update_accessible_state(self._checks, self._checks.text())
        self._checks_scroll.setVisible(not only_overwrite)
        self._fields_group.setVisible(bool(self._field_edits))
        if field := self._field_edits.get("overwrite_confirmed"):
            self._fields.setRowVisible(field, overwrite or self._overwrite_requested())
        self._preflight_button.setText("下一步" if only_overwrite else "重新检查")
        self._preflight_button.setAccessibleName(self._preflight_button.text())
        for field in self._field_edits.values():
            field.setEnabled(blocked)
        self._preflight_button.setVisible(blocked)
        self._edit_button.setVisible(not blocked and bool(self._field_edits))
        self._confirm_button.setVisible(not blocked)
        self._confirm_button.setText("替换并保存" if self._overwrite_requested() else "继续")
        self._confirm_button.setAccessibleName(self._confirm_button.text())

    def _overwrite_requested(self):
        field = self._field_edits.get("overwrite_confirmed")
        return field is not None and field.isChecked()

    def _return_to_edit(self):
        super()._return_to_edit()
        if self._embedded:
            self._heading.show()
            self._heading.setText("修改保存位置")
            self._fields_group.setVisible(bool(self._field_edits))
            self._checks_scroll.hide()
            self._preflight_button.show()
            self._edit_button.hide()
            self._confirm_button.hide()

    def render_preflight_error(self, message):
        super().render_preflight_error(message)
        if self._embedded:
            self._heading.show()
            self._heading.setText("无法开始")
            self._checks_scroll.show()
            self._preflight_button.show()
            self._confirm_button.hide()
            self._edit_button.setVisible(bool(self._field_edits))

    def set_execution_running(self, running):
        super().set_execution_running(running)
        if self._embedded:
            self._heading.setText(f"正在{self.operation_label}…" if running else "")
            self._heading.setVisible(running)
            self._source_name.setVisible(running)
            self._checks_scroll.setVisible(not running)
            self._fields_group.hide()
            self._preflight_button.hide()
            self._edit_button.hide()
            self._confirm_button.hide()
            self._close_button.setVisible(not running)
            self._stop.setVisible(running)

    def _cancel_task(self):
        if not self._action_context or not self._execution_running:
            return
        facade, ref, owner = self._action_context
        self._stop.setEnabled(False)
        try:
            facade.tasks.cancel(ref, owner)
        except TransitionError:
            # Publication may already have won the race. Wait for its actual receipt.
            self._heading.setText("正在完成最后一步…")
        else:
            self._heading.setText("正在取消…")

    def display_report(self, view, examine):
        self._checks_scroll.hide()
        self._heading.hide()
        self._source_name.hide()
        self._progress.hide()
        self._close_button.setText("返回")
        self._details.setPlainText(self._checks.text() + "\n\n" + self._details.toPlainText())
        self._details.setMinimumHeight(60)
        self._details.setMaximumHeight(125)
        layout = self.layout()
        layout.setStretch(0, 0)
        layout.setStretch(layout.count() - 2, 0)
        layout.insertWidget(layout.indexOf(self._details_button), view, 1)
        footer = layout.itemAt(layout.count() - 1).layout()
        footer.insertWidget(0, self._details_button)
        footer.addWidget(examine)
        view.show()
        examine.show()
        self._details_button.show()

    def start_if_safe(self):
        """Only the initial explicit panel action can submit a clean preflight."""
        QTimer.singleShot(0, self._start_initial_check)

    def _start_initial_check(self):
        if not self.isVisible() or self._preflight_running or self._execution_running or self._preflight is not None:
            return
        if self._overwrite_requested():
            return
        self._auto_confirm = True
        self._request_preflight()

    def bind_write_actions(self, facade, ref, owner):
        self._action_context = (facade, ref, owner)

    def set_preflight_running(self, running):
        if running and self._handoff is not None:
            self._handoff.hide()
            self._handoff.deleteLater()
            self._handoff = None
        super().set_preflight_running(running)
        if running and self._embedded:
            self._heading.show()
            self._heading.setText("正在检查文件…")
            self._fields_group.hide()
            self._checks_scroll.hide()
            self._preflight_button.hide()
            self._edit_button.hide()
            self._confirm_button.hide()
        if not running and self._auto_confirm:
            self._auto_confirm = False
            checked = self._preflight
            if (
                checked is not None
                and checked.ready
                and all(check.status is PreflightCheckStatus.PASSED for check in checked.checks)
                and self.isVisible()
            ):
                self._confirm()

    def render_execution(self, activity, result):
        if self._embedded and self._execution_running and not activity.is_terminal and self._stop.isEnabled():
            stage = dict(activity.progress).get("fomod_stage")
            if stage:
                self._heading.setText(stage_label(stage, preview=not self._plan.editable_fields))
        review = None
        if self._execution_running and activity.is_terminal and result is not None and self._action_context:
            if self._take_review is not None:
                review = self._take_review(activity.run_id)
                if review is not None:
                    self.review_ready.emit(review)
            self._handoff = add_package_action(self.findChild(QDialogButtonBox), *self._action_context)
        super().render_execution(activity, result)
        if self._embedded and activity.is_terminal:
            if review is not None and self._checks.property("tbStatusId") in {"partial", "completed"}:
                output = next(iter(result.artifact_refs), "")
                if review.status != "published" or output:
                    self.report_available.emit(review, output)
                    self._show_warnings(result)
        elif review is not None and review.status in {"analysis", "review"}:
            self._close_button.setText("返回检查翻译")

    def _show_warnings(self, result):
        messages = []
        if self._checks.property("tbStatusId") == "partial":
            messages.append("安装包已保存，部分操作未完成。请查看详情。")
        if any(item.code == "FOMOD_HISTORY_SAVE_FAILED" for item in result.diagnostics):
            messages.append("本次翻译记录未保存。关闭窗口后无法再查看。")
        if messages:
            self._heading.setText("\n".join(messages))
            self._heading.setWordWrap(True)
            ComponentStyle.apply_state(self._heading, SemanticState.WARNING)
            self._heading.show()
