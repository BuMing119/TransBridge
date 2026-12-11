# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Workbench column widths, manual visibility overrides and header menu."""

from __future__ import annotations

from PyQt6.QtCore import QObject, Qt
from PyQt6.QtGui import QFontMetrics
from PyQt6.QtWidgets import QHeaderView, QMenu

from .translation_table_columns import (
    COL_CHECK,
    COL_CONTEXT,
    COL_INDEX,
    COL_KEY,
    COL_MARK,
    COL_ORIGINAL,
    COL_TRANSLATION,
)

_OPTIONAL_COLUMNS = (
    (COL_INDEX, "显示序号 (#)", 64),
    (COL_MARK, "显示标签列", 48),
    (COL_KEY, "显示 Key 列", 180),
    (COL_CONTEXT, "显示字段列", 104),
)


class TranslationTableHeader(QObject):
    def __init__(self, header: QHeaderView):
        super().__init__(header)
        self._header = header
        self._user_toggled_columns: set[int] = set()
        self._resizing_index = False
        self._user_resized_index = False
        header.setMinimumSectionSize(28)
        header.setSectionResizeMode(COL_CHECK, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(COL_CHECK, 32)
        for column, _, width in _OPTIONAL_COLUMNS:
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            header.resizeSection(column, width)
        header.setSectionResizeMode(COL_ORIGINAL, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_TRANSLATION, QHeaderView.ResizeMode.Stretch)
        header.sectionResized.connect(self._on_header_section_resized)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self.show_menu)

    def set_labels_visible(self, visible: bool) -> None:
        if COL_MARK not in self._user_toggled_columns:
            self._header.setSectionHidden(COL_MARK, not visible)

    def sync_index_width(self, total_rows: int, metrics: QFontMetrics) -> None:
        if self._user_resized_index:
            return
        target = max(56, metrics.horizontalAdvance(str(max(1, total_rows))) + 24)
        if self._header.sectionSize(COL_INDEX) == target:
            return
        self._resizing_index = True
        try:
            self._header.resizeSection(COL_INDEX, target)
        finally:
            self._resizing_index = False

    def _on_header_section_resized(self, logical_index: int, _old_size: int, _new_size: int) -> None:
        if logical_index == COL_INDEX and not self._resizing_index:
            self._user_resized_index = True

    def show_menu(self, pos) -> None:
        menu = QMenu(self._header)
        for col, title, _ in _OPTIONAL_COLUMNS:
            action = menu.addAction(title)
            action.setCheckable(True)
            action.setChecked(not self._header.isSectionHidden(col))
            action.toggled.connect(lambda checked, column=col: self._toggle_optional_column(column, checked))
        try:
            menu.exec(self._header.mapToGlobal(pos))
        finally:
            menu.deleteLater()

    def _toggle_optional_column(self, column: int, visible: bool) -> None:
        self._user_toggled_columns.add(column)
        self._header.setSectionHidden(column, not visible)
