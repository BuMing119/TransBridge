# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Explicit, recorded decisions about an unresolved Nexus request."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.nexus.contracts import NexusError
from transbridge.application.nexus.journal import ReleaseRecord
from transbridge.application.nexus.privacy import validate_public_text
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, configure_dialog
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.foundation.components.review import style_dialog_buttons

from .history_row import page_title
from .presentation import heading, note, section


class ManualReviewDialog(QDialog):
    def __init__(self, parent: QWidget, record: ReleaseRecord, step_name: str):
        super().__init__(parent)
        configure_dialog(self)
        self.setProperty("tbNexusPage", True)
        self.setWindowTitle("手动核对")
        self.resize(480, 456)
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setSpacing(14)
        plan = record.intent.plan()
        page = plan.selection.page
        banner, content = section(step_name, icon="cloud", hero=True)
        content.addWidget(heading(page_title(page)))
        content.addWidget(note(f"{plan.metadata.name} · {plan.metadata.version}"))
        layout.addWidget(banner)
        layout.addWidget(note("只在本机记录账号、时间和核对结果。无法确定时请取消。"))
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.addLayout(form)
        step = record.next_step.step
        self._file_step = step == "file"
        self._choice = ElidedComboBox()
        self._choice.addItem("请选择", None)
        if not self._file_step or not (record.file_id or record.version_id or record.game_scoped_id):
            self._choice.addItem("确认未提交", False)
        if step != "upload":
            self._choice.addItem("确认已提交", True)
        self._file = QLineEdit(record.file_id or (plan.selection.file.file_id if plan.selection.file else ""))
        self._version = QLineEdit(record.version_id)
        self._detail = QLineEdit()
        self._detail.setMaxLength(1024)
        self._detail.setPlaceholderText("你在网站上看到了什么？")
        for label, field in (
            ("核对结果", self._choice),
            ("文件编号", self._file),
            ("版本编号", self._version),
            ("说明", self._detail),
        ):
            ComponentStyle.apply_static(field, ComponentKind.INPUT)
            form.addRow(label, field)
            field.setAccessibleName(label)
            if isinstance(field, QLineEdit):
                field.textChanged.connect(self._validate)
        self._choice.currentIndexChanged.connect(self._validate)
        self._hint = note()
        layout.addWidget(self._hint)
        layout.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        style_dialog_buttons(buttons, primary=QDialogButtonBox.StandardButton.Save)
        self._save = buttons.button(QDialogButtonBox.StandardButton.Save)
        self._save.setText("保存到本机")
        self._save.setAutoDefault(False)
        cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setText("取消")
        cancel.setDefault(True)
        outer.addWidget(buttons)
        self._form = form
        self._validate()

    def _validate(self) -> None:
        submitted = self._choice.currentData()
        need_ids = self._file_step and submitted is True
        self._form.setRowVisible(self._file, need_ids)
        self._form.setRowVisible(self._version, need_ids)
        reason = ""
        if submitted is None:
            reason = "请先在汉化页面核对结果。"
        elif need_ids and not (self._file.text().strip() and self._version.text().strip()):
            reason = "在「我的 Mod」中选中文件和版本，点击「查看编号」。"
        elif not self._detail.text().strip():
            reason = "请填写说明，不要包含密钥或下载链接。"
        else:
            try:
                for value in self.decision().values():
                    if isinstance(value, str):
                        validate_public_text(value)
            except NexusError as exc:
                reason = str(exc)
        self._hint.setText(reason or ("确认未提交后，才能重试。请确保网站没有收到这次操作。" if not submitted else ""))
        self._hint.setVisible(bool(self._hint.text()))
        self._save.setEnabled(not reason)

    def decision(self) -> dict[str, str | bool]:
        submitted = self._choice.currentData()
        result = {"submitted": submitted, "detail": self._detail.text().strip()}
        if self._file_step and submitted:
            result.update(file_id=self._file.text().strip(), version_id=self._version.text().strip())
        return result
