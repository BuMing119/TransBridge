# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from transbridge.ui.foundation.components import SemanticState

from .._ui_primitives import add_paratranz_text_field, style_paratranz_button, style_paratranz_input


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
