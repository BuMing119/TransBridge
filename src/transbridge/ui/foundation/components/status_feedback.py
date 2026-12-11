# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bounded status text with a stable, keyboard-accessible detail action."""

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from .component_style import ComponentDensity, ComponentKind, ComponentStyle
from .elided_label import ElidedLabel, reserve_text_width
from .review import literal_tooltip, style_dialog_buttons
from .surfaces import configure_dialog
from .text_comparison import ReviewText


def open_text_details(parent: QWidget, title: str, message: str) -> QDialog:
    dialog = configure_dialog(QDialog(parent))
    dialog.setWindowTitle(title)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.resize(620, 340)
    layout = QVBoxLayout(dialog)
    details = ReviewText(title, dialog)
    details.set_text(message)
    layout.addWidget(details, 1)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dialog)
    buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
    style_dialog_buttons(buttons)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.open()
    details.editor.setFocus()
    return dialog


class StatusLabel(ElidedLabel):
    """Keep verbatim text separately from the single line rendered by Qt."""

    message_changed = pyqtSignal(str)

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(parent=parent)
        self.message = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt override
        self.set_summary(text)

    def set_summary(self, summary: str, *, diagnostic: str = "") -> None:
        self.message = f"{summary}\n\n{diagnostic}" if diagnostic else summary
        self.set_full_text(" ".join(summary.split()))
        self.setToolTip(literal_tooltip(self.message))
        self.setAccessibleDescription(self.message)
        self.message_changed.emit(self.message)

    def clear(self) -> None:
        self.setText("")


class StatusFeedback(QWidget):
    """Reserve one row in every state, including while feedback is empty."""

    def __init__(self, title: str, parent=None, *, label: StatusLabel | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.label = label if label is not None else StatusLabel()
        self.label.setAccessibleName(title)
        policy = self.label.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.label.setSizePolicy(policy)
        self.details = QPushButton("详情…", self)
        self.details.setAccessibleName(f"查看完整{title}")
        self.details.setAutoDefault(False)
        ComponentStyle.apply_static(self.details, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        self.details.setEnabled(bool(self.label.message))
        self.details.clicked.connect(lambda: open_text_details(self, title, self.label.message))
        self.label.message_changed.connect(lambda message: self.details.setEnabled(bool(message)))
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.label, 1)
        row.addWidget(self.details)


class ReservedTextButton(QPushButton):
    """Keep a finite set of labels at the same width when the font changes."""

    def __init__(self, text: str, candidates: tuple[str, ...], parent=None) -> None:
        super().__init__(text, parent)
        self._candidates = candidates

    def refresh_width(self) -> None:
        self.setMinimumWidth(0)
        reserve_text_width(self, self._candidates)

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if hasattr(self, "_candidates") and event.type() in {QEvent.Type.StyleChange, QEvent.Type.FontChange}:
            self.refresh_width()
