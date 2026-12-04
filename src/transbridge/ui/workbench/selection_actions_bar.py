# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Contextual bulk-action bar shown only when Workbench rows are selected."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from transbridge.converter.translation_entry import STAGE_QUESTIONABLE, STAGE_TRANSLATED
from transbridge.ui.foundation.components import (
    ComponentDensity,
    ComponentKind,
    ComponentStyle,
    ElidedLabel,
    SemanticState,
)
from transbridge.ui.foundation.components.selection_footer import SelectionFooter, SelectionFooterBar
from transbridge.ui.foundation.components.status_feedback import StatusFeedback


class SelectionActionsBar(SelectionFooterBar):
    """Workbench actions and their existing selection intents."""

    ai_requested = pyqtSignal()
    stage_requested = pyqtSignal(int)
    label_menu_requested = pyqtSignal(object)
    clear_selection_requested = pyqtSignal()

    def __init__(self, parent=None) -> None:
        self._ai_btn = QPushButton("AI 翻译所选")
        self._translated_btn = QPushButton("标为已翻译")
        self._doubt_btn = QPushButton("标为有疑问")
        self._label_btn = QPushButton("打标签…")
        self._clear_btn = QPushButton("取消选择")
        actions = (self._ai_btn, self._translated_btn, self._doubt_btn, self._label_btn)
        super().__init__(actions, self._clear_btn, "已选词条批量操作", parent)
        for button in (*actions, self._clear_btn):
            ComponentStyle.apply_static(button, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        self._count_label = self.count_label
        self._count_label.setAccessibleName("当前已选词条数量")
        ComponentStyle.apply_state(self._ai_btn, SemanticState.PRIMARY)
        self._ai_btn.clicked.connect(self.ai_requested.emit)
        self._translated_btn.clicked.connect(lambda: self.stage_requested.emit(STAGE_TRANSLATED))
        self._doubt_btn.clicked.connect(lambda: self.stage_requested.emit(STAGE_QUESTIONABLE))
        self._label_btn.clicked.connect(self._open_labels)
        self._clear_btn.clicked.connect(self.clear_selection_requested.emit)

    def _open_labels(self) -> None:
        self.label_menu_requested.emit(self.more_button if self._label_btn.isHidden() else self._label_btn)

    def update_selection(self, count: int, *, ai_enabled: bool, edit_enabled: bool) -> None:
        safe_count = max(0, count)
        self._ai_btn.setEnabled(safe_count > 0 and ai_enabled)
        self._translated_btn.setEnabled(safe_count > 0 and edit_enabled)
        self._doubt_btn.setEnabled(safe_count > 0 and edit_enabled)
        self._label_btn.setEnabled(safe_count > 0)
        self.set_selection(safe_count, f"已选 {safe_count} 条")


class WorkbenchSelectionFooter(QWidget):
    def __init__(self, bar: SelectionActionsBar, status: QWidget | None, parent=None) -> None:
        super().__init__(parent)
        idle = QWidget()
        row = QHBoxLayout(idle)
        row.setContentsMargins(2, 0, 2, 0)
        self.count_label = ElidedLabel("已选 0 条 / 共 0 条", idle)
        font = self.count_label.font()
        font.setPointSize(9)
        self.count_label.setFont(font)
        self.count_label.setAccessibleName("Workbench 词条计数")
        row.addWidget(self.count_label, 1)
        if status is not None:
            row.addWidget(status, 2)
        self._terminology = self._error = ""
        self._feedback = StatusFeedback("工作台状态", self)
        footer = QHBoxLayout(self)
        footer.setContentsMargins(0, 0, 0, 0)
        footer.addWidget(SelectionFooter(idle, bar, self), 3)
        footer.addWidget(self._feedback, 2)

    def set_terminology(self, message: str) -> None:
        self._terminology = message
        self._refresh_feedback()

    def set_error(self, message: str) -> None:
        self._error = message
        self._refresh_feedback()

    def _refresh_feedback(self) -> None:
        self._feedback.label.setText("\n\n".join(filter(None, (self._error, self._terminology))))
        state = SemanticState.ERROR if self._error else SemanticState.INFO
        if self._feedback.label.property("tbSemanticState") != state.value:
            ComponentStyle.apply_state(self._feedback.label, state)


__all__ = ["SelectionActionsBar", "WorkbenchSelectionFooter"]
