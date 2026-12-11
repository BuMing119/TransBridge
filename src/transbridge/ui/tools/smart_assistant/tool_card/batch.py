# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..operation_preview import OperationPreview, operation_name, operation_summary
from ..theme_support import BUTTON_STRUCTURE_STYLE, CARD_STRUCTURE_STYLE, SmartAssistantTheme


class BatchToolCard(QWidget):
    all_executed = pyqtSignal(list)
    all_ignored = pyqtSignal(list)

    def __init__(self, steps: list, parent=None, *, theme: SmartAssistantTheme | None = None):
        super().__init__(parent)
        self._steps = steps
        self._pending = True
        self._expired = False
        self._theme = theme or SmartAssistantTheme()
        self.setObjectName("BatchToolCard")
        self.setProperty("tbSurface", "card")
        self.setStyleSheet(CARD_STRUCTURE_STYLE)
        self.setAccessibleName(f"批量工具确认，共 {len(steps)} 步")
        self.setAccessibleDescription("等待选择全部执行或跳过")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(4)
        self._labels = [QLabel(f"批量执行（共 {len(steps)} 步）")]
        layout.addWidget(self._labels[0])
        for step in steps:
            label = QLabel(f"· {operation_name(step)}\n{operation_summary(step)}")
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            self._labels.append(label)
            layout.addWidget(label)
        self._preview = OperationPreview(steps)
        layout.addWidget(self._preview)
        self._results: dict[int, bool] = {}
        self._result_statuses: dict[int, str] = {}
        self._result_label = QLabel("")
        self._result_label.setWordWrap(True)
        self._result_label.setTextFormat(Qt.TextFormat.PlainText)
        self._result_label.hide()
        layout.addWidget(self._result_label)
        row = QHBoxLayout()
        self._exec_btn = QPushButton("全部执行")
        self._skip_btn = QPushButton("跳过")
        for button in (self._exec_btn, self._skip_btn):
            button.setStyleSheet(BUTTON_STRUCTURE_STYLE)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._exec_btn.setAccessibleName("全部执行工具")
        self._skip_btn.setAccessibleName("跳过全部工具")
        self._exec_btn.clicked.connect(self._on_execute)
        self._skip_btn.clicked.connect(self._on_ignore)
        row.addStretch()
        row.addWidget(self._exec_btn)
        row.addWidget(self._skip_btn)
        layout.addLayout(row)
        self.apply_theme(self._theme)

    def set_change_previews(self, previews):
        self._preview.set_previews(previews)
        for index, (step, preview) in enumerate(zip(self._steps, previews, strict=True), 1):
            self._labels[index].setText(f"· {operation_name(step)}\n{operation_summary(step, preview)}")

    def apply_theme(self, theme: SmartAssistantTheme) -> None:
        self._theme = theme
        theme.apply_semantic(self, "warning", background=True)
        for label in self._labels:
            theme.apply_semantic(label, "default")
        theme.apply_semantic(self._exec_btn, "success", background=True)
        theme.apply_semantic(self._skip_btn, "muted", background=True)

    def expire(self) -> None:
        self._expired = True
        self._pending = False
        self._exec_btn.setEnabled(False)
        self._skip_btn.setEnabled(False)
        self._exec_btn.setText("已失效")
        self.setAccessibleDescription("批量确认已失效，请使用当前请求的确认操作")

    def set_step_result(self, index: int, success: bool, message: str, *, status: str = "") -> None:
        self._results[index] = success
        self._result_statuses[index] = status
        icon = (
            "[CANCELLED]"
            if status == "cancelled"
            else "[?]"
            if status == "unknown"
            else "[OK]"
            if success
            else "[FAIL]"
        )
        self._labels[index + 1].setText(f"{icon} {operation_name(self._steps[index])}：{message}")
        total = len(self._steps)
        count = len(self._results)
        text = f"已返回 {count}/{total} 步结果，{sum(self._results.values())} 步成功"
        self._result_label.setText(text)
        self._result_label.show()
        if count == total:
            statuses = self._result_statuses.values()
            text = "已完成" if all(self._results.values()) else "存在失败"
            if "cancelled" in statuses or "unknown" in statuses:
                text = "请核对结果"
            elif "started" in statuses:
                text = "已启动任务" if all(self._results.values()) else "存在失败"
            self._exec_btn.setText(text)
        self.setAccessibleDescription(text)

    def interrupt(self) -> None:
        self._exec_btn.setText("结果待核对")
        self._result_label.setText(f"已停止跟进；收到 {len(self._results)}/{len(self._steps)} 步结果，其余结果待核对。")
        self._result_label.show()
        self.setAccessibleDescription(self._result_label.text())

    def _on_execute(self) -> None:
        if not self._pending:
            return
        self.mark_executing()
        self.all_executed.emit(self._steps)

    def mark_executing(self) -> None:
        if self._expired:
            return
        self._pending = False
        self._exec_btn.setEnabled(False)
        self._skip_btn.setEnabled(False)
        self._exec_btn.setText("执行中...")
        self.setAccessibleDescription("批量工具执行中")

    def restore_pending(self) -> None:
        """Keep a current proposal usable when switching its project was cancelled."""
        if self._expired:
            return
        self._pending = True
        self._exec_btn.setEnabled(True)
        self._skip_btn.setEnabled(True)
        self._exec_btn.setText("全部执行")
        self.setAccessibleDescription("等待选择全部执行或跳过")

    def _on_ignore(self) -> None:
        if not self._pending:
            return
        self._pending = False
        self._exec_btn.setEnabled(False)
        self._skip_btn.setEnabled(False)
        self.setAccessibleDescription("批量工具已跳过")
        self._exec_btn.setText("已跳过")
        self.all_ignored.emit(self._steps)
