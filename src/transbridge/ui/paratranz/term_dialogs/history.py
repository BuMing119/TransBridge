# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from PyQt6.QtCore import QSize
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QTableWidget, QTableWidgetItem, QVBoxLayout

from transbridge.ui.foundation.components.review import literal_tooltip, style_dialog_buttons

from .._ui_primitives import style_paratranz_table, wrap_paratranz_table_surface


class TermHistoryDialog(QDialog):
    """展示单条术语修改历史的对话框。"""

    def __init__(self, term_name: str, history: list, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"术语历史 — {term_name}")
        self.resize(QSize(760, 420))
        self._init_ui(history)

    def _init_ui(self, history: list):
        layout = QVBoxLayout(self)

        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(["时间", "操作者", "操作类型", "修改字段", "修改前", "修改后"])
        style_paratranz_table(
            self._table,
            fixed_widths={0: 140, 1: 100, 2: 80, 3: 80},
            stretch_columns=(4, 5),
        )
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setWordWrap(False)
        layout.addWidget(wrap_paratranz_table_surface(self._table, self))

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        style_dialog_buttons(buttons)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._fill(history)

    def _fill(self, history: list):
        self._table.setRowCount(len(history))
        for row, entry in enumerate(history):
            user = entry.get("user") or {}
            nickname = user.get("nickname") or str(entry.get("uid", ""))
            created_at = (entry.get("createdAt") or "")[:19].replace("T", " ")
            operation = entry.get("operation") or ""
            field = entry.get("field") or ""
            from_val = str(entry.get("from") or "")
            to_val = str(entry.get("to") or "")

            for col, val in enumerate([created_at, nickname, operation, field, from_val, to_val]):
                item = QTableWidgetItem(val)
                item.setToolTip(literal_tooltip(val))
                self._table.setItem(row, col, item)
