# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Start-page typography, actions and status indicators shared by Nexus views."""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import QEvent, QObject, QSize, Qt
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState, ThemedCard, WrappingLabel
from transbridge.ui.foundation.tabler_icons import tabler_icon, tabler_pixmap


def page_layout(page: QWidget) -> QVBoxLayout:
    page.setProperty("tbNexusPage", True)
    page.setMaximumWidth(992)
    layout = QVBoxLayout(page)
    layout.setContentsMargins(16, 20, 16, 18)
    layout.setSpacing(16)
    return layout


def heading(text: str, *, large: bool = False) -> WrappingLabel:
    label = WrappingLabel(text)
    label.setProperty("tbNexusTitle" if large else "tbStartPanelHeading", True)
    return label


class PageTitle(QWidget):
    """Use the start center's title and icon tile, keeping text first on narrow screens."""

    def __init__(self, title: str, icon: str):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self._tile = QLabel()
        self._tile.setFixedSize(44, 44)
        self._tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._tile.setObjectName("startBrandTile")
        _Glyph(self._tile, icon, "brand", 24)
        self._title = heading(title, large=True)
        layout.addWidget(self._tile)
        layout.addWidget(self._title, 1)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        title_width = self._title.fontMetrics().horizontalAdvance(self._title.text())
        self._tile.setVisible(event.size().width() >= title_width + 60)


def note(text: str = "") -> WrappingLabel:
    label = WrappingLabel(text)
    label.setProperty("tbSecondary", True)
    return label


class _Glyph(QObject):
    """Refresh only this control's icon when the active palette or display changes."""

    def __init__(self, widget: QLabel | QPushButton, icon: str, semantic: str, size: int):
        super().__init__(widget)
        self._icon = icon
        self._semantic = semantic
        self._size = size
        widget.installEventFilter(self)
        self._paint(widget)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        state_changed = event.type() == QEvent.Type.DynamicPropertyChange and event.propertyName() == b"tbSemanticState"
        if state_changed or event.type() in (
            QEvent.Type.PaletteChange,
            QEvent.Type.EnabledChange,
            QEvent.Type.DevicePixelRatioChange,
            QEvent.Type.Show,
        ):
            self._paint(watched)
        return False

    def _paint(self, widget: QLabel | QPushButton) -> None:
        if self._semantic == "brand":
            widget.setPixmap(
                tabler_pixmap(
                    self._icon, self._size, QApplication.palette().base().color(), dpr=widget.devicePixelRatioF()
                )
            )
            return
        semantic = "on-accent" if widget.property("tbSemanticState") == "primary" else self._semantic
        icon = tabler_icon(widget, self._icon, self._size, semantic=semantic)
        if isinstance(widget, QLabel):
            widget.setPixmap(icon.pixmap(QSize(self._size, self._size), widget.devicePixelRatioF()))
        else:
            widget.setIcon(icon)


def section(title: str = "", *, icon: str = "", hero: bool = False) -> tuple[ThemedCard, QVBoxLayout]:
    card = ThemedCard()
    card.setProperty("tbNexusPanel", "hero" if hero else "section")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(10)
    if title or icon:
        row = QHBoxLayout()
        row.setSpacing(10)
        if icon:
            tile = QLabel()
            tile.setProperty("tbNexusTile", True)
            tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tile.setFixedSize(34, 34)
            _Glyph(tile, icon, "accent", 20)
            row.addWidget(tile)
        if title:
            row.addWidget(heading(title), 1)
        layout.addLayout(row)
    return card, layout


class _Badge(QLabel):
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().paintEvent(event)
        if not self.text():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.palette().color(self.foregroundRole()))
        painter.drawEllipse(8, (self.height() - 6) // 2, 6, 6)
        painter.end()


def badge(text: str = "", tone: str = "neutral") -> QLabel:
    label = _Badge()
    label.setProperty("tbNexusBadge", True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    set_badge(label, text, tone)
    return label


def set_badge(label: QLabel, text: str, tone: str = "neutral") -> None:
    label.setText(text)
    state = SemanticState.DEFAULT if tone == "neutral" else SemanticState(tone)
    if state.value != label.property("tbSemanticState"):
        ComponentStyle.apply_state(label, state)
        label.updateGeometry()


def action(
    text: str, callback: Callable | None, *, icon: str = "", primary: bool = False, quiet: bool = False
) -> QPushButton:
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    ComponentStyle.apply_static(button, ComponentKind.BUTTON)
    if primary:
        ComponentStyle.apply_state(button, SemanticState.PRIMARY)
    elif quiet:
        button.setProperty("tbStartBrowse", True)
    if icon:
        button.setIconSize(QSize(16, 16))
        _Glyph(button, icon, "accent" if quiet else "navigation", 16)
    if callback is not None:
        button.clicked.connect(callback)
    return button


def human_size(size: int) -> str:
    if size < 1024:
        return f"{size:,} 字节"
    if size < 1024**2:
        unit, divisor = "KB", 1024
    elif size < 1024**3:
        unit, divisor = "MB", 1024**2
    else:
        unit, divisor = "GB", 1024**3
    return f"{size / divisor:.1f}".removesuffix(".0") + f" {unit}"
