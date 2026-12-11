# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QSizePolicy, QWidget


class ElidedLabel(QLabel):
    """Single-line label whose full text never creates a variable minimum width."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full_text = ""
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_full_text(text)

    @property
    def full_text(self) -> str:
        return self._full_text

    def set_full_text(self, text: str) -> None:
        self._full_text = str(text)
        self.setAccessibleDescription(self._full_text)
        self._refresh_visible_text()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._refresh_visible_text()

    def _refresh_visible_text(self) -> None:
        available = max(0, self.contentsRect().width())
        visible = self.fontMetrics().elidedText(self._full_text, Qt.TextElideMode.ElideRight, available)
        super().setText(visible)


def reserve_text_width(widget: QWidget, candidates: tuple[str, ...]) -> int:
    """Reserve the largest size hint of a finite set of runtime labels."""

    if not candidates or not hasattr(widget, "text") or not hasattr(widget, "setText"):
        return widget.minimumWidth()
    original = widget.text()
    width = widget.minimumWidth()
    for candidate in candidates:
        widget.setText(candidate)
        width = max(width, widget.sizeHint().width())
    widget.setText(original)
    widget.setMinimumWidth(width)
    return width
