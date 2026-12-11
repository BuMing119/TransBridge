# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from __future__ import annotations

from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QDialog, QFrame, QWidget

from .component_style import ComponentKind, ComponentStyle


def make_separator(parent: QWidget | None = None) -> QFrame:
    """Draw a single logical pixel using the current palette's divider colour."""
    line = QFrame(parent)
    line.setObjectName("tbSeparator")
    line.setFixedHeight(1)
    line.setBackgroundRole(QPalette.ColorRole.Mid)
    line.setAutoFillBackground(True)
    return line


def configure_dialog(dialog: QDialog) -> QDialog:
    ComponentStyle.apply_static(dialog, ComponentKind.DIALOG)
    dialog.setProperty("tbDialog", True)
    return dialog


class ThemedCard(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        ComponentStyle.apply_static(self, ComponentKind.CARD)
