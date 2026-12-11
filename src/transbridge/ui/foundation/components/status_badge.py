# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from __future__ import annotations

from PyQt6.QtWidgets import QLabel, QWidget

from .component_style import ComponentDensity, ComponentKind, ComponentStyle, SemanticState


class StatusBadge(QLabel):
    """A text-first status cue; colour may supplement but never replace text."""

    def __init__(
        self,
        text: str = "",
        state: SemanticState | str = SemanticState.DEFAULT,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        ComponentStyle.apply_static(self, ComponentKind.BADGE, ComponentDensity.COMPACT)
        self.set_status(text, state)

    def set_status(self, text: str, state: SemanticState | str) -> None:
        self.setText(text)
        ComponentStyle.apply_state(self, state)
        accessible = text.strip() or SemanticState(state).value
        self.setAccessibleName(accessible)
        self.setAccessibleDescription(accessible)
