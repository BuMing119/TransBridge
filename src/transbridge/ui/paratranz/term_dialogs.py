# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Dialogs for creating, editing, and viewing history of ParaTranz terms."""

from __future__ import annotations

from PyQt6.QtCore import QSize
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from transbridge.ui.foundation.components import SemanticState
from transbridge.ui.foundation.components.review import literal_tooltip, style_dialog_buttons

from ._ui_primitives import (
    add_paratranz_text_field,
    style_paratranz_button,
    style_paratranz_input,
    style_paratranz_table,
    wrap_paratranz_table_surface,
)


class TermFormDialog(QDialog):
    def __init__(self, term: dict | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("添加术语" if term is None else "编辑术语")
        self._is_new = term is None
        self.setMinimumWidth(360)
        self._init_ui(term or {})

    def _init_ui(self, term: dict):
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self._term_input = QLineEdit(term.get("term", ""))
        style_paratranz_input(self._term_input)
        form.addRow("原文 *", self._term_input)

        self._trans_input = QLineEdit(term.get("translation", ""))
        style_paratranz_input(self._trans_input)
        form.addRow("译文 *", self._trans_input)

        self._pos_combo = QComboBox()
        self._pos_combo.addItems(["", "noun", "verb", "adj", "adv"])
        pos = term.get("pos", "")
        idx = self._pos_combo.findText(pos)
        if idx >= 0:
            self._pos_combo.setCurrentIndex(idx)
        style_paratranz_input(self._pos_combo)
        form.addRow("词性", self._pos_combo)

        self._note_input = add_paratranz_text_field(form, "注释", term.get("note") or "")

        self._case_check = QCheckBox("大小写敏感")
        self._case_check.setChecked(bool(term.get("caseSensitive", False)))
        form.addRow("", self._case_check)

        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        ok_btn = QPushButton("添加术语" if self._is_new else "保存修改")
        style_paratranz_button(ok_btn, SemanticState.PRIMARY)
        ok_btn.clicked.connect(self._validate)
        cancel_btn = QPushButton("取消")
        style_paratranz_button(cancel_btn)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(ok_btn)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

    def _validate(self):
        if not self._term_input.text().strip() or not self._trans_input.text().strip():
            QMessageBox.warning(self, "提示", "原文和译文不能为空")
            return
        self.accept()

    def get_data(self) -> dict:
        return {
            "term": self._term_input.text().strip(),
            "translation": self._trans_input.text().strip(),
            "pos": self._pos_combo.currentText() or None,
            "note": self._note_input.toPlainText().strip() or None,
            "caseSensitive": self._case_check.isChecked(),
        }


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


__all__ = ["TermFormDialog", "TermHistoryDialog"]
