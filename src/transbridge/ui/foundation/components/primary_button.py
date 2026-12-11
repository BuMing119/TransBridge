# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from __future__ import annotations

from PyQt6.QtWidgets import QPushButton, QWidget

from .component_style import ComponentKind, ComponentStyle, SemanticState


class AccentButton(QPushButton):
    """Compatibility type for primary actions styled by semantic properties."""


def make_primary_button(text: str, parent: QWidget | None = None) -> QPushButton:
    button = AccentButton(text, parent)
    ComponentStyle.apply_static(button, ComponentKind.BUTTON)
    ComponentStyle.apply_state(button, SemanticState.PRIMARY)
    if text.strip():
        button.setAccessibleName(text.strip())
    return button
