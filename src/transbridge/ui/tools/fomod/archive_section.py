# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Expandable groups for optional settings on the archive picker."""

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy

from transbridge.ui.foundation.components import WrappingLabel
from transbridge.ui.foundation.tabler_icons import tabler_icon


class ArchiveSection(QPushButton):
    """Show the current choice even when the fields are collapsed."""

    def __init__(self, title: str, glyph: str, parent):
        super().__init__(parent)
        self._glyph = glyph
        self.setObjectName("startCreationChoice")
        self.setAutoDefault(False)
        self.setCheckable(True)
        self.setAccessibleName(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 8, 14, 8)
        row.setSpacing(12)
        self._icon = QLabel(self)
        self._icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon.setObjectName("startCreationIcon")
        self._icon.setFixedSize(32, 32)
        row.addWidget(self._icon)
        heading = QLabel(title, self)
        heading.setObjectName("startCreationTitle")
        row.addWidget(heading)
        self.summary = WrappingLabel(parent=self)
        self.summary.setProperty("tbSecondary", True)
        self.summary.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.summary, 1)
        self._chevron = QLabel(self)
        row.addWidget(self._chevron)
        for label in (self._icon, heading, self.summary, self._chevron):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.toggled.connect(self._refresh_icons)
        self._refresh_icons()

    def changeEvent(self, event):  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "_chevron"):
            self._refresh_icons()

    def _refresh_icons(self):
        self._icon.setPixmap(tabler_icon(self, self._glyph, 18, semantic="accent").pixmap(18, 18))
        arrow = "chevron-down" if self.isChecked() else "chevron-right"
        self._chevron.setPixmap(tabler_icon(self, arrow, 16).pixmap(16, 16))


class UpdateSection(ArchiveSection):
    def __init__(self, parent):
        super().__init__("更新已有汉化", "refresh", parent)

    def show_sources(self, has_translation: bool, has_original: bool, history_count: int):
        selected = []
        if has_translation:
            selected.append("汉化包")
        if has_original:
            selected.append("原版 MOD")
        if history_count:
            selected.append(f"{history_count:,} 条翻译记录")
        summary = " · ".join(selected)
        self.setAccessibleDescription(summary)
        self.summary.setText(summary)
