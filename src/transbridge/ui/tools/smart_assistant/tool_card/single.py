# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ElidedLabel, reserve_text_width

from ..operation_preview import OperationPreview, operation_name, operation_summary
from ..theme_support import BUTTON_STRUCTURE_STYLE, CARD_STRUCTURE_STYLE, SmartAssistantTheme


class ToolCard(QWidget):
    executed = pyqtSignal(dict)
    ignored = pyqtSignal(dict)

    def __init__(self, step: dict, parent=None, *, theme: SmartAssistantTheme | None = None):
        super().__init__(parent)
        self._step = step
        self._pending = True
        self._expired = False
        self._theme = theme or SmartAssistantTheme()
        self.setObjectName("ToolCard")
        self.setProperty("tbSurface", "card")
        self.setStyleSheet(CARD_STRUCTURE_STYLE)
        tool_name = operation_name(step)
        self.setAccessibleName(f"工具确认：{tool_name}")
        self.setAccessibleDescription("等待选择执行或忽略")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)
        title_text = tool_name
        self._title = ElidedLabel(title_text)
        self._title.setTextFormat(Qt.TextFormat.PlainText)
        self._title.setToolTip(title_text)
        self._title.setAccessibleDescription(title_text)
        layout.addWidget(self._title)
        self._args_label = QLabel(operation_summary(step))
        self._args_label.setTextFormat(Qt.TextFormat.PlainText)
        self._args_label.setWordWrap(True)
        layout.addWidget(self._args_label)
        self._preview = OperationPreview([step])
        layout.addWidget(self._preview)
        row = QHBoxLayout()
        self._exec_btn = QPushButton("执行")
        self._exec_btn.setAccessibleName(f"执行工具 {tool_name}")
        self._ignore_btn = QPushButton("忽略")
        self._ignore_btn.setAccessibleName(f"忽略工具 {tool_name}")
        for button in (self._exec_btn, self._ignore_btn):
            button.setStyleSheet(BUTTON_STRUCTURE_STYLE)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        reserve_text_width(
            self._exec_btn,
            ("执行", "执行中...", "执行失败", "已完成", "已取消", "已启动任务", "结果待核对", "已失效", "已忽略"),
        )
        self._exec_btn.clicked.connect(self._on_execute)
        self._ignore_btn.clicked.connect(self._on_ignore)
        row.addStretch()
        row.addWidget(self._exec_btn)
        row.addWidget(self._ignore_btn)
        layout.addLayout(row)
        self._result_label = ElidedLabel("")
        self._result_label.setTextFormat(Qt.TextFormat.PlainText)
        self._result_label.setVisible(False)
        layout.addWidget(self._result_label)
        self.apply_theme(self._theme)

    def set_change_previews(self, previews):
        self._preview.set_previews(previews)
        self._args_label.setText(operation_summary(self._step, previews[0]))

    def apply_theme(self, theme: SmartAssistantTheme) -> None:
        self._theme = theme
        theme.apply_semantic(self, "warning", background=True)
        theme.apply_semantic(self._title, "default")
        if self._args_label is not None:
            theme.apply_semantic(self._args_label, "muted")
        theme.apply_semantic(self._exec_btn, "success", background=True)
        theme.apply_semantic(self._ignore_btn, "muted", background=True)
        state = self._result_label.property("tbSemanticState") or "muted"
        theme.apply_semantic(self._result_label, str(state))

    def set_result(self, success: bool, message: str, *, status: str = "") -> None:
        self._pending = False
        state = "muted" if status in {"cancelled", "unknown"} else "success" if success else "error"
        icon = (
            "[CANCELLED]"
            if status == "cancelled"
            else "[?]"
            if status == "unknown"
            else "[OK]"
            if success
            else "[FAIL]"
        )
        result_text = f"{icon} {message}"
        self._result_label.set_full_text(result_text)
        self._result_label.setToolTip(result_text)
        self._result_label.setAccessibleDescription(result_text)
        self._result_label.setVisible(True)
        self._exec_btn.setEnabled(False)
        self._ignore_btn.setEnabled(False)
        labels = {"cancelled": "已取消", "started": "已启动任务", "unknown": "结果待核对"}
        self._exec_btn.setText(labels.get(status, "已完成" if success else "执行失败"))
        self._theme.mark_status(self._result_label, message, state)
        self._theme.apply_semantic(self._result_label, state)
        self.setAccessibleDescription(f"工具执行{message}")

    def interrupt(self) -> None:
        self._exec_btn.setText("结果待核对")
        self._result_label.set_full_text("已停止跟进此操作；未收到最终结果，请核对任务或请求记录。")
        self._result_label.setVisible(True)
        self.setAccessibleDescription("操作已中断跟进，结果待核对")

    def expire(self) -> None:
        self._expired = True
        self._pending = False
        self._exec_btn.setEnabled(False)
        self._ignore_btn.setEnabled(False)
        self._exec_btn.setText("已失效")
        self.setAccessibleDescription("确认已失效，请使用当前请求的确认操作")

    def _on_execute(self) -> None:
        if not self._pending:
            return
        self.mark_executing()
        self.executed.emit(self._step)

    def mark_executing(self) -> None:
        if self._expired:
            return
        self._pending = False
        self._exec_btn.setEnabled(False)
        self._ignore_btn.setEnabled(False)
        self._exec_btn.setText("执行中...")
        self.setAccessibleDescription("工具执行中")

    def restore_pending(self) -> None:
        """Keep a current proposal usable when switching its project was cancelled."""
        if self._expired:
            return
        self._pending = True
        self._exec_btn.setEnabled(True)
        self._ignore_btn.setEnabled(True)
        self._exec_btn.setText("执行")
        self.setAccessibleDescription("等待选择执行或忽略")

    def _on_ignore(self) -> None:
        if not self._pending:
            return
        self._pending = False
        self._exec_btn.setEnabled(False)
        self._ignore_btn.setEnabled(False)
        self.setAccessibleDescription("工具已忽略")
        self._exec_btn.setText("已忽略")
        self.ignored.emit(self._step)
