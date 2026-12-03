# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Dialogs for creating or editing ParaTranz project metadata and permissions."""

from __future__ import annotations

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

from ._ui_primitives import add_paratranz_text_field, style_paratranz_button, style_paratranz_input


class EditProjectDialog(QDialog):
    def __init__(self, project: dict, parent=None):
        super().__init__(parent)
        self._project = project
        self.setWindowTitle("编辑项目信息")
        self.setMinimumWidth(400)
        self._init_ui()
        self._populate(project)

    def _init_ui(self):
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self._name = QLineEdit()
        self._name.setPlaceholderText("必填")
        style_paratranz_input(self._name)
        form.addRow("项目名称 *", self._name)

        self._desc = add_paratranz_text_field(form, "项目说明")

        self._game = QLineEdit()
        style_paratranz_input(self._game)
        form.addRow("所属游戏", self._game)

        def _combo(items):
            cb = QComboBox()
            cb.addItems(items)
            style_paratranz_input(cb)
            return cb

        self._privacy = _combo(["公开 (0)", "内部 (1)", "私密 (2)"])
        form.addRow("隐私设置", self._privacy)
        self._download = _combo(["公开 (0)", "内部 (1)", "私密 (2)"])
        form.addRow("下载权限", self._download)
        self._issue_mode = _combo(["公开 (0)", "内部 (1)", "私密 (2)"])
        form.addRow("讨论权限", self._issue_mode)
        self._review_mode = _combo(["无须 (0)", "一次 (1)", "二次 (2)"])
        form.addRow("校对等级", self._review_mode)
        self._join_mode = _combo(["公开 (0)", "申请 (1)", "测试 (2)", "私密 (3)"])
        form.addRow("加入方式", self._join_mode)

        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        ok_btn = QPushButton("保存修改")
        style_paratranz_button(ok_btn, SemanticState.PRIMARY)
        ok_btn.clicked.connect(self._validate)
        cancel_btn = QPushButton("取消")
        style_paratranz_button(cancel_btn)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(ok_btn)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

    def _populate(self, p: dict):
        self._name.setText(p.get("name", ""))
        self._desc.setPlainText(p.get("desc") or p.get("description") or "")
        self._game.setText(p.get("game") or "")
        self._privacy.setCurrentIndex(p.get("privacy", 0))
        self._download.setCurrentIndex(p.get("download", 0))
        self._issue_mode.setCurrentIndex(p.get("issueMode", 0))
        self._review_mode.setCurrentIndex(p.get("reviewMode", 0))
        self._join_mode.setCurrentIndex(p.get("joinMode", 0))

    def _validate(self):
        if not self._name.text().strip():
            QMessageBox.warning(self, "提示", "项目名称不能为空")
            return
        self.accept()

    def get_data(self) -> dict:
        return {
            "name": self._name.text().strip(),
            "desc": self._desc.toPlainText().strip(),
            "game": self._game.text().strip() or None,
            "privacy": self._privacy.currentIndex(),
            "download": self._download.currentIndex(),
            "issueMode": self._issue_mode.currentIndex(),
            "reviewMode": self._review_mode.currentIndex(),
            "joinMode": self._join_mode.currentIndex(),
        }


class NewProjectDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("新建项目")
        self.setMinimumWidth(380)
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self._name = QLineEdit()
        self._name.setPlaceholderText("必填")
        style_paratranz_input(self._name)
        form.addRow("项目名称 *", self._name)

        self._desc = add_paratranz_text_field(form, "项目说明")

        self._source = QLineEdit("en")
        style_paratranz_input(self._source)
        form.addRow("源语言", self._source)

        self._dest = QLineEdit("zh-CN")
        style_paratranz_input(self._dest)
        form.addRow("目标语言", self._dest)

        self._game = QLineEdit()
        style_paratranz_input(self._game)
        form.addRow("所属游戏", self._game)

        def _combo(items):
            cb = QComboBox()
            cb.addItems(items)
            style_paratranz_input(cb)
            return cb

        self._privacy = _combo(["公开 (0)", "内部 (1)", "私密 (2)"])
        form.addRow("隐私设置", self._privacy)
        self._download = _combo(["公开 (0)", "内部 (1)", "私密 (2)"])
        form.addRow("下载权限", self._download)
        self._issue_mode = _combo(["公开 (0)", "内部 (1)", "私密 (2)"])
        form.addRow("讨论权限", self._issue_mode)
        self._review_mode = _combo(["无须 (0)", "一次 (1)", "二次 (2)"])
        form.addRow("校对等级", self._review_mode)
        self._join_mode = _combo(["公开 (0)", "申请 (1)", "测试 (2)", "私密 (3)"])
        form.addRow("加入方式", self._join_mode)

        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        ok_btn = QPushButton("创建项目")
        style_paratranz_button(ok_btn, SemanticState.PRIMARY)
        ok_btn.clicked.connect(self._validate)
        cancel_btn = QPushButton("取消")
        style_paratranz_button(cancel_btn)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(ok_btn)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

    def _validate(self):
        if not self._name.text().strip():
            QMessageBox.warning(self, "提示", "项目名称不能为空")
            return
        self.accept()

    def get_data(self) -> dict:
        return {
            "name": self._name.text().strip(),
            "desc": self._desc.toPlainText().strip(),
            "source": self._source.text().strip() or "en",
            "dest": self._dest.text().strip() or "zh-CN",
            "game": self._game.text().strip() or None,
            "privacy": self._privacy.currentIndex(),
            "download": self._download.currentIndex(),
            "issueMode": self._issue_mode.currentIndex(),
            "reviewMode": self._review_mode.currentIndex(),
            "joinMode": self._join_mode.currentIndex(),
        }


__all__ = ["EditProjectDialog", "NewProjectDialog"]
