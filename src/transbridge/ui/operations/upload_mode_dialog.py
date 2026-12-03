# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Choose the file layout before opening the upload window."""

from PyQt6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

from transbridge.application.upload_policy import ProjectRole
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, configure_dialog
from transbridge.ui.foundation.components.review import style_dialog_buttons


def apply_operation_access(combo, access):
    first = -1
    for index in range(combo.count()):
        reason = access.operation_denial(combo.itemData(index))
        item = combo.model().item(index)
        item.setToolTip(reason or "")
        item.setEnabled(reason is None)
        if first < 0 and reason is None:
            first = index
    combo.setCurrentIndex(first)


def confirm_force_upload(parent, mode: str) -> bool:
    if mode != "trans_force":
        return True
    dialog = QMessageBox(parent)
    dialog.setIcon(QMessageBox.Icon.Warning)
    dialog.setWindowTitle("确认强制更新译文")
    dialog.setText("强制导入会用本地差异译文覆盖 ParaTranz 上的对应译文，包括人工译文。")
    dialog.setInformativeText(
        "后台会按文件比对当前云端译文，只上传本地非空且不同的译文。空译文或纯空白译文会跳过。\n\n确定要继续强制上传吗？"
    )
    dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
    dialog.button(QMessageBox.StandardButton.Yes).setText("仍要强制上传")
    dialog.button(QMessageBox.StandardButton.Cancel).setText("取消")
    style_dialog_buttons(dialog, danger=QMessageBox.StandardButton.Yes)
    dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
    dialog.setEscapeButton(QMessageBox.StandardButton.Cancel)
    confirmed = dialog.exec() == QMessageBox.StandardButton.Yes
    dialog.deleteLater()
    return confirmed


class UploadModeDialog(QDialog):
    def __init__(self, parent=None, *, access=None, edit=None):
        super().__init__(parent)
        configure_dialog(self)
        self.setWindowTitle("上传到 ParaTranz")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("选择上传方式", self))

        self._plain = QRadioButton("普通上传", self)
        self._categorized = QRadioButton("分类上传", self)
        self._group = QButtonGroup(self)
        for button in (self._plain, self._categorized):
            self._group.addButton(button)
            layout.addWidget(button)
        self._plain.setChecked(True)
        self.access = access
        self._edit = edit
        if access is not None:
            self._apply_layout()
            if access.role == ProjectRole.OWNER and edit is not None:
                settings = QPushButton("编辑项目政策", self)
                ComponentStyle.apply_static(settings, ComponentKind.BUTTON)
                settings.clicked.connect(self._edit_policy)
                layout.addWidget(settings)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("下一步")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        style_dialog_buttons(buttons, primary=QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _apply_layout(self):
        for categorized, button in ((False, self._plain), (True, self._categorized)):
            allowed = self.access.allows_layout(categorized)
            button.setEnabled(allowed)
            required = "普通上传" if categorized else "分类上传"
            button.setToolTip("" if allowed else f"项目规定使用{required}。")
        if not self._plain.isEnabled():
            self._categorized.setChecked(True)
        elif not self._categorized.isEnabled():
            self._plain.setChecked(True)

    def _edit_policy(self):
        try:
            access = self._edit(self.access, self)
        except (RuntimeError, ValueError) as exc:
            QMessageBox.warning(self, "无法编辑政策", str(exc))
            self.reject()
            return
        if access is not None:
            self.access = access
            self._apply_layout()

    @property
    def categorized(self) -> bool:
        return self._categorized.isChecked()
