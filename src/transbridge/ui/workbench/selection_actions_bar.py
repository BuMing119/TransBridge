# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Contextual bulk-action bar shown only when Workbench rows are selected."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QFrame, QLabel, QPushButton

from transbridge.converter.translation_entry import STAGE_QUESTIONABLE, STAGE_TRANSLATED
from transbridge.ui.foundation.components import ComponentDensity, ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout


class SelectionActionsBar(QFrame):
    """Surface batch operations for checked/selected rows without reserving idle space."""

    ai_requested = pyqtSignal()
    stage_requested = pyqtSignal(int)
    label_menu_requested = pyqtSignal(object)
    clear_selection_requested = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("tbSelectionActionsBar")
        self.setAccessibleName("已选词条批量操作")

        layout = FilterFlowLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(8)

        self._count_label = QLabel("已选 0 条", self)
        count_font = self._count_label.font()
        count_font.setBold(True)
        self._count_label.setFont(count_font)
        self._count_label.setAccessibleName("当前已选词条数量")
        layout.addWidget(self._count_label)

        self._ai_btn = QPushButton("AI 翻译所选", self)
        ComponentStyle.apply_static(self._ai_btn, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        ComponentStyle.apply_state(self._ai_btn, SemanticState.PRIMARY)
        self._ai_btn.clicked.connect(self.ai_requested.emit)
        layout.addWidget(self._ai_btn)

        self._translated_btn = QPushButton("标为已翻译", self)
        ComponentStyle.apply_static(self._translated_btn, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        self._translated_btn.clicked.connect(lambda: self.stage_requested.emit(STAGE_TRANSLATED))
        layout.addWidget(self._translated_btn)

        self._doubt_btn = QPushButton("标为有疑问", self)
        ComponentStyle.apply_static(self._doubt_btn, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        self._doubt_btn.clicked.connect(lambda: self.stage_requested.emit(STAGE_QUESTIONABLE))
        layout.addWidget(self._doubt_btn)

        self._label_btn = QPushButton("打标签…", self)
        ComponentStyle.apply_static(self._label_btn, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        self._label_btn.clicked.connect(lambda: self.label_menu_requested.emit(self._label_btn))
        layout.addWidget(self._label_btn)

        self._clear_btn = QPushButton("取消选择", self)
        ComponentStyle.apply_static(self._clear_btn, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        self._clear_btn.clicked.connect(self.clear_selection_requested.emit)
        layout.addWidget(self._clear_btn)

        self.hide()

    def update_selection(self, count: int, *, ai_enabled: bool, edit_enabled: bool) -> None:
        safe_count = max(0, count)
        self._count_label.setText(f"已选 {safe_count} 条")
        self._ai_btn.setEnabled(safe_count > 0 and ai_enabled)
        self._translated_btn.setEnabled(safe_count > 0 and edit_enabled)
        self._doubt_btn.setEnabled(safe_count > 0 and edit_enabled)
        self._label_btn.setEnabled(safe_count > 0)
        self.setVisible(safe_count > 0)


__all__ = ["SelectionActionsBar"]
