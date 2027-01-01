# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compose a new ParaTranz discussion."""

from PyQt6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from transbridge.ui.foundation.components import SemanticState

from ._ui_primitives import style_paratranz_button, style_paratranz_input


class NewIssueDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("新建讨论")
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self._title_input = QLineEdit()
        self._title_input.setPlaceholderText("必填")
        style_paratranz_input(self._title_input)
        form.addRow("标题 *", self._title_input)
        self._content_input = QTextEdit()
        self._content_input.setPlaceholderText("支持 Markdown")
        self._content_input.setMinimumHeight(100)
        style_paratranz_input(self._content_input)
        form.addRow("内容", self._content_input)
        layout.addLayout(form)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        ok_btn = QPushButton("发起")
        style_paratranz_button(ok_btn, SemanticState.PRIMARY)
        ok_btn.clicked.connect(self._validate)
        cancel_btn = QPushButton("取消")
        style_paratranz_button(cancel_btn)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(ok_btn)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

    def _validate(self):
        if not self._title_input.text().strip():
            QMessageBox.warning(self, "提示", "标题不能为空")
            return
        self.accept()

    def get_data(self):
        return {
            "title": self._title_input.text().strip(),
            "content": self._content_input.toPlainText().strip(),
        }
