# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Single-line editor feedback with keyboard-accessible diagnostic details."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ComponentDensity, ComponentKind, ComponentStyle, ElidedLabel
from transbridge.ui.foundation.components.review import literal_tooltip, style_dialog_buttons
from transbridge.ui.foundation.components.text_comparison import ReviewText


class DialogueStatusView(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._message = ""
        self._error = ""
        self.context_reason = ElidedLabel(parent=self)
        self.context_reason.setAccessibleName("话题与对话状态")
        self.message = ElidedLabel(parent=self)
        self.message.setAccessibleName("词条编辑状态")
        for label in (self.context_reason, self.message):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.hide()
        self.details_button = QPushButton("详情…", self)
        self.details_button.setAccessibleName("查看完整词条编辑提示")
        self.details_button.setAutoDefault(False)
        self.details_button.setEnabled(False)
        ComponentStyle.apply_static(self.details_button, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        self.details_button.clicked.connect(self._show_details)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.message, 1)
        row.addWidget(self.context_reason, 1)
        row.addStretch()
        row.addWidget(self.details_button)

    def show_message(self, message: str, *, error: bool = False) -> None:
        if error:
            self._error = message
        else:
            self._message = message
        self._refresh_message()

    def show_context_reason(self, reason: str, visible: bool) -> None:
        self._set_text(self.context_reason, reason, visible)

    def _refresh_message(self) -> None:
        text = self._error or self._message
        self._set_text(self.message, text, bool(text))

    def _set_text(self, label: ElidedLabel, text: str, visible: bool) -> None:
        summary = " ".join(text.split())
        label.set_full_text(summary)
        label.setToolTip(literal_tooltip(text))
        label.setAccessibleDescription(text)
        label.setVisible(visible)
        self.details_button.setEnabled(bool(self._visible_messages()))

    def _visible_messages(self) -> list[str]:
        return [label.accessibleDescription() for label in (self.message, self.context_reason) if not label.isHidden()]

    def _show_details(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("词条编辑提示")
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.resize(620, 340)
        layout = QVBoxLayout(dialog)
        details = ReviewText("完整提示", dialog)
        details.set_text("\n\n".join(self._visible_messages()))
        layout.addWidget(details, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dialog)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        style_dialog_buttons(buttons)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.open()
        details.editor.setFocus()
