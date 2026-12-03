# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Keyboard-accessible full text for the current matching-original candidate."""

from collections.abc import Callable

from PyQt6.QtCore import QItemSelectionModel, QModelIndex
from PyQt6.QtGui import QTextOption
from PyQt6.QtWidgets import QLabel, QPlainTextEdit, QTableWidget, QVBoxLayout

from transbridge.ui.foundation.components.review import literal_tooltip as literal_tooltip, style_readonly_field


def add_current_translation_preview(
    layout: QVBoxLayout, table: QTableWidget, column: int, translation_at: Callable[[int], str]
) -> None:
    label = QLabel("当前候选译文(&V)")
    field = QPlainTextEdit()
    style_readonly_field(field)
    field.setWordWrapMode(QTextOption.WrapMode.WordWrap)
    field.setAccessibleName("当前候选译文")
    field.setPlaceholderText("当前候选没有译文")
    field.setTabChangesFocus(True)
    label.setBuddy(field)
    layout.addWidget(label)
    layout.addWidget(field, 1)

    def show_current(index: QModelIndex) -> None:
        field.setPlainText(translation_at(index.row()) if index.isValid() else "")

    table.selectionModel().currentRowChanged.connect(show_current)
    if table.rowCount():
        table.setCurrentCell(0, column, QItemSelectionModel.SelectionFlag.NoUpdate)
