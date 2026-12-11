# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from PyQt6.QtWidgets import (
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

from .._strings_common import _STAGE_LABELS
from .._ui_primitives import add_paratranz_text_field, style_paratranz_button, style_paratranz_input


class _CreateStringDialog(QDialog):
    def __init__(self, files: list, parent=None):
        super().__init__(parent)
        self.setWindowTitle("创建词条")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self._key = QLineEdit()
        style_paratranz_input(self._key)
        self._key.setPlaceholderText("必填，唯一键名")
        form.addRow("键名 *", self._key)

        self._original = QLineEdit()
        style_paratranz_input(self._original)
        self._original.setPlaceholderText("必填，原文")
        form.addRow("原文 *", self._original)

        self._translation = add_paratranz_text_field(form, "译文")
        self._translation.setPlaceholderText("可选，译文")

        self._file_combo = QComboBox()
        style_paratranz_input(self._file_combo)
        self._file_combo.addItem("不指定文件", None)
        for f in files:
            self._file_combo.addItem(f.get("name", str(f.get("id"))), f.get("id"))
        form.addRow("所属文件", self._file_combo)

        self._stage_combo = QComboBox()
        style_paratranz_input(self._stage_combo)
        for val, name in _STAGE_LABELS.items():
            if val != -2:
                self._stage_combo.addItem(name, val)
        form.addRow("状态", self._stage_combo)

        self._context = QLineEdit()
        style_paratranz_input(self._context)
        self._context.setPlaceholderText("可选，上下文说明")
        form.addRow("上下文", self._context)

        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        ok_btn = QPushButton("创建")
        style_paratranz_button(ok_btn, SemanticState.PRIMARY)
        ok_btn.clicked.connect(self._validate)
        cancel_btn = QPushButton("取消")
        style_paratranz_button(cancel_btn)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(ok_btn)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

    def _validate(self):
        if not self._key.text().strip():
            QMessageBox.warning(self, "提示", "键名不能为空")
            return
        if not self._original.text().strip():
            QMessageBox.warning(self, "提示", "原文不能为空")
            return
        self.accept()

    def get_data(self) -> dict:
        data = {
            "key": self._key.text().strip(),
            "original": self._original.text().strip(),
            "translation": self._translation.toPlainText().strip(),
            "stage": self._stage_combo.currentData(),
        }
        file_id = self._file_combo.currentData()
        if file_id is not None:
            data["file"] = file_id
        ctx = self._context.text().strip()
        if ctx:
            data["context"] = ctx
        return data
