# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Palette-driven legend shared by the translation progress surfaces."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QLabel, QWidget


def stage_colors(palette: QPalette) -> tuple[QColor, QColor, QColor]:
    # Keep the warning fill distinct at miniature track sizes.
    warning = palette.dark().color()
    yellow = QColor.fromHsv(
        46, max(150, warning.hsvSaturation()), 236 if palette.base().color().lightness() > 128 else 255
    )
    return palette.link().color(), palette.linkVisited().color(), yellow


class TranslationProgressLegend(QLabel):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setTextFormat(Qt.TextFormat.RichText)

    def refresh_palette(self, palette: QPalette) -> None:
        self.setText(
            "　".join(
                f'<span style="color:{color.name()}">●</span> {label}'
                for color, label in zip(stage_colors(palette), ("已翻译", "已校对", "有疑问"), strict=True)
            )
        )
