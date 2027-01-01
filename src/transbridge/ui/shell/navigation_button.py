# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Shared geometry, palette helpers, and custom-painted navigation buttons."""

from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import QEasingCurve, QEvent, QRectF, QSize, Qt, QVariantAnimation
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPen, QPixmap
from PyQt6.QtWidgets import QFrame, QSizePolicy, QToolButton, QWidget

from transbridge.ui.foundation.tabler_icons import tabler_mode_icon, tabler_pixmaps

NAV_RAIL_WIDTH = 160
NAV_RAIL_MARGIN_X = 10
NAV_RAIL_MARGIN_Y = 12
NAV_PRIMARY_HEIGHT = 40
NAV_PRIMARY_RADIUS = 8.0
NAV_PRIMARY_SPACING = 4
NAV_UTILITY_HEIGHT = 34
NAV_UTILITY_RADIUS = 7.0
NAV_UTILITY_SPACING = 2
NAV_ICON_SIZE = 18
NAV_ICON_LEFT = 12
NAV_ICON_TEXT_GAP = 10
NAV_TEXT_LEFT = NAV_ICON_LEFT + NAV_ICON_SIZE + NAV_ICON_TEXT_GAP
NAV_RIGHT_PADDING = 12
NAV_INDICATOR_WIDTH = 3.0
NAV_INDICATOR_HEIGHT = 18.0
NAV_INDICATOR_RADIUS = 1.5
NAV_UPDATE_DOT_SIZE = 6.0
NAV_DPR_CHANGE = getattr(QEvent.Type, "DevicePixelRatioChange", None)


@dataclass(frozen=True, slots=True)
class NavigationIconSpec:
    """All inputs to the standard QIcon and the custom-painted button states."""

    icon_id: str
    size: int
    dpr: float
    text: QColor
    link: QColor
    disabled: QColor
    idle: QColor

    @classmethod
    def for_button(cls, button: QToolButton, icon_id: str, *, utility: bool) -> NavigationIconSpec:
        palette = button.palette()
        active = QPalette.ColorGroup.Active
        text = palette.color(active, QPalette.ColorRole.Text)
        return cls(
            icon_id,
            NAV_ICON_SIZE,
            button.devicePixelRatioF(),
            text,
            palette.color(active, QPalette.ColorRole.Link),
            palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text),
            palette.color(active, QPalette.ColorRole.Shadow) if utility else text,
        )

    def render(self) -> tuple[QIcon, QPixmap, QPixmap, QPixmap]:
        # Keep supersampled pixmaps for custom painting and subpixel rotation.
        paint_dpr = max(2.0, self.dpr)
        normal, active, disabled, idle, hover, accent = tabler_pixmaps(
            self.icon_id,
            self.size,
            (self.text, self.dpr),
            (self.link, self.dpr),
            (self.disabled, self.dpr),
            (self.idle, paint_dpr),
            (self.text, paint_dpr),
            (self.link, paint_dpr),
        )
        return tabler_mode_icon(normal, active, disabled), idle, hover, accent


def blend_colors(first: QColor, second: QColor, progress: float) -> QColor:
    """Linearly interpolate two QColors with clamped progress in [0.0, 1.0]."""

    clamped = max(0.0, min(1.0, float(progress)))
    return QColor.fromRgbF(*(a + (b - a) * clamped for a, b in zip(first.getRgbF(), second.getRgbF(), strict=True)))


def neutral_hover_color(palette: QPalette) -> QColor:
    return blend_colors(palette.color(QPalette.ColorRole.Base), palette.color(QPalette.ColorRole.Shadow), 0.085)


def neutral_press_color(palette: QPalette) -> QColor:
    return blend_colors(palette.color(QPalette.ColorRole.Base), palette.color(QPalette.ColorRole.Shadow), 0.14)


def selected_fill_color(palette: QPalette) -> QColor:
    return palette.color(QPalette.ColorRole.Highlight)


def selected_hover_color(palette: QPalette) -> QColor:
    return blend_colors(palette.color(QPalette.ColorRole.Highlight), palette.color(QPalette.ColorRole.Link), 0.06)


def selected_press_color(palette: QPalette) -> QColor:
    return blend_colors(palette.color(QPalette.ColorRole.Highlight), palette.color(QPalette.ColorRole.Link), 0.11)


def nav_divider_color(palette: QPalette) -> QColor:
    base = palette.color(QPalette.ColorRole.Base)
    mid = palette.color(QPalette.ColorRole.Mid)
    weight = 0.45 if base.lightness() < 128 else 0.72
    return blend_colors(base, mid, weight)


class _NavigationPaint:
    def __init__(self, palette: QPalette, enabled: bool) -> None:
        group = QPalette.ColorGroup.Active if enabled else QPalette.ColorGroup.Disabled
        self.text = palette.color(group, QPalette.ColorRole.Text)
        self.muted = palette.color(group, QPalette.ColorRole.Shadow)
        self.accent = palette.color(group, QPalette.ColorRole.Link)
        self.focus_pen = QPen(self.accent, 1.5)
        self.hover = neutral_hover_color(palette)
        self.press = neutral_press_color(palette)
        self.selected = selected_fill_color(palette)
        self.selected_hover = selected_hover_color(palette)
        self.selected_press = selected_press_color(palette)


class NavigationDivider(QFrame):
    """Subtle horizontal separator between primary navigation and utilities."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("tbNavigationDivider")
        self.setFixedHeight(17)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._pen: QPen | None = None

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.EnabledChange, QEvent.Type.ActivationChange):
            self._pen = None

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        del event
        if self._pen is None:
            self._pen = QPen(nav_divider_color(self.palette()), 1)
        painter = QPainter(self)
        y = self.height() // 2
        left = 6
        right = max(left, self.width() - 6)
        painter.setPen(self._pen)
        painter.drawLine(left, y, right, y)
        painter.end()


class NavigationButton(QToolButton):
    """Full-width Fluent navigation button with unified icon/text grid and pill indicator."""

    def __init__(self, parent: QWidget | None = None, *, utility: bool = False) -> None:
        super().__init__(parent)
        self._utility = utility
        self._paint: _NavigationPaint | None = None
        self._icon_id: str | None = None
        self._icon_inputs: NavigationIconSpec | None = None
        self._idle_pixmap = QPixmap()
        self._hover_pixmap = QPixmap()
        self._accent_pixmap = QPixmap()
        self.setProperty("tbNavItem", True)
        if utility:
            self.setProperty("tbNavIntent", True)
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setIconSize(QSize(NAV_ICON_SIZE, NAV_ICON_SIZE))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._hover = self._animation(150)
        self._press = self._animation(100)
        self._active = self._animation(180)
        self.pressed.connect(lambda: self._transition(self._press, 1.0))
        self.released.connect(lambda: self._transition(self._press, 0.0))
        self.toggled.connect(
            lambda checked: self._transition(self._active, 1.0 if checked and not self._utility else 0.0)
        )

    def _animation(self, duration: int) -> QVariantAnimation:
        animation = QVariantAnimation(self)
        animation.setDuration(duration)
        animation.setStartValue(0.0)
        animation.setEndValue(0.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.valueChanged.connect(lambda _value: self.update())
        return animation

    def _transition(self, animation: QVariantAnimation, target: float) -> None:
        current = animation.currentValue()
        animation.stop()
        animation.setStartValue(current)
        animation.setEndValue(target)
        if self.isVisible():
            animation.start()
        else:
            animation.setCurrentTime(animation.duration())
            self.update()

    def set_icon_id(self, icon_id: str) -> None:
        self._icon_id = icon_id
        self.refresh_icons()

    def refresh_icons(self) -> None:
        if not self._icon_id:
            return
        inputs = NavigationIconSpec.for_button(self, self._icon_id, utility=self._utility)
        if self._icon_inputs == inputs:
            return
        icon, self._idle_pixmap, self._hover_pixmap, self._accent_pixmap = inputs.render()
        self._icon_inputs = inputs
        self.setIcon(icon)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        fm = self.fontMetrics()
        min_height = NAV_UTILITY_HEIGHT if self._utility else NAV_PRIMARY_HEIGHT
        pad_y = 10 if self._utility else 14
        width = NAV_TEXT_LEFT + fm.horizontalAdvance(self.text()) + NAV_RIGHT_PADDING
        return QSize(width, max(min_height, fm.height() + pad_y))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.sizeHint()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().enterEvent(event)
        if self.isEnabled():
            self._transition(self._hover, 1.0)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().leaveEvent(event)
        self._transition(self._hover, 0.0)

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        if event.type() == NAV_DPR_CHANGE and getattr(self, "_icon_id", None):
            self.refresh_icons()
        return handled

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if not hasattr(self, "_hover"):
            return
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.EnabledChange, QEvent.Type.ActivationChange):
            # Qt can emit several palette changes while applying one stylesheet.
            self._paint = None
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            self._transition(self._hover, 0.0)
            self._transition(self._press, 0.0)
        if event.type() == QEvent.Type.PaletteChange:
            self.refresh_icons()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt override
        for animation in (self._hover, self._press, self._active):
            animation.stop()
            animation.setCurrentTime(0)
        for animation in (self._hover, self._press):
            animation.setStartValue(0.0)
            animation.setEndValue(0.0)
        active_target = 1.0 if self.isChecked() and not self._utility else 0.0
        self._active.setStartValue(active_target)
        self._active.setEndValue(active_target)
        super().hideEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        active_target = 1.0 if self.isChecked() and not self._utility else 0.0
        self._active.stop()
        self._active.setStartValue(active_target)
        self._active.setEndValue(active_target)
        self._active.setCurrentTime(self._active.duration())
        self.refresh_icons()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        del event
        hover = float(self._hover.currentValue())
        press = float(self._press.currentValue())
        active = 0.0 if self._utility else float(self._active.currentValue())
        if self._paint is None:
            self._paint = _NavigationPaint(self.palette(), self.isEnabled())
        colors = self._paint
        accent = colors.accent
        radius = NAV_UTILITY_RADIUS if self._utility else NAV_PRIMARY_RADIUS

        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)

        bounds = QRectF(self.rect())
        neutral_bg = blend_colors(colors.hover, colors.press, press)
        sel_bg = blend_colors(colors.selected, colors.selected_hover, hover)
        if press > 0.0:
            sel_bg = blend_colors(sel_bg, colors.selected_press, press)
        painter.setPen(Qt.PenStyle.NoPen)
        for color, opacity in ((neutral_bg, max(hover, press)), (sel_bg, active)):
            if opacity > 0.0:
                color.setAlphaF(opacity)
                painter.setBrush(color)
                painter.drawRoundedRect(bounds, radius, radius)

        if self.hasFocus() and self.isEnabled():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(colors.focus_pen)
            painter.drawRoundedRect(bounds.adjusted(1.0, 1.0, -1.0, -1.0), radius, radius)

        if not self._utility and active > 0.01:
            pill_h = NAV_INDICATOR_HEIGHT * (0.35 + 0.65 * active)
            pill_y = (self.height() - pill_h) / 2.0
            painter.setOpacity(active)
            painter.setBrush(accent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(
                QRectF(0.0, pill_y, NAV_INDICATOR_WIDTH, pill_h),
                NAV_INDICATOR_RADIUS,
                NAV_INDICATOR_RADIUS,
            )
            painter.setOpacity(1.0)

        icon_rect = QRectF(NAV_ICON_LEFT, (self.height() - NAV_ICON_SIZE) / 2.0, NAV_ICON_SIZE, NAV_ICON_SIZE)
        if not self._idle_pixmap.isNull():
            if not self.isEnabled():
                painter.setOpacity(0.4)
                painter.drawPixmap(icon_rect, self._idle_pixmap, QRectF(self._idle_pixmap.rect()))
                painter.setOpacity(1.0)
            elif self._utility:
                emphasis = max(hover, press)
                for pixmap, opacity in ((self._idle_pixmap, 1.0 - emphasis), (self._hover_pixmap, emphasis)):
                    if opacity > 0.0:
                        painter.setOpacity(opacity)
                        painter.drawPixmap(icon_rect, pixmap, QRectF(pixmap.rect()))
                painter.setOpacity(1.0)
            else:
                for pixmap, opacity in ((self._idle_pixmap, 1.0 - active), (self._accent_pixmap, active)):
                    if opacity > 0.0:
                        painter.setOpacity(opacity)
                        painter.drawPixmap(icon_rect, pixmap, QRectF(pixmap.rect()))
                painter.setOpacity(1.0)

        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold if (not self._utility and self.isChecked()) else QFont.Weight.Normal)
        painter.setFont(font)
        if self._utility:
            foreground = blend_colors(colors.muted, colors.text, max(hover, press)) if self.isEnabled() else colors.text
        else:
            foreground = blend_colors(colors.text, accent, active) if self.isEnabled() else colors.text
        painter.setPen(foreground)
        text_rect = QRectF(
            NAV_TEXT_LEFT,
            0.0,
            max(0.0, self.width() - NAV_TEXT_LEFT - NAV_RIGHT_PADDING),
            self.height(),
        )
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        painter.end()


__all__ = [
    "NAV_DPR_CHANGE",
    "NAV_ICON_LEFT",
    "NAV_ICON_SIZE",
    "NAV_ICON_TEXT_GAP",
    "NAV_INDICATOR_HEIGHT",
    "NAV_INDICATOR_RADIUS",
    "NAV_INDICATOR_WIDTH",
    "NAV_PRIMARY_HEIGHT",
    "NAV_PRIMARY_RADIUS",
    "NAV_PRIMARY_SPACING",
    "NAV_RAIL_MARGIN_X",
    "NAV_RAIL_MARGIN_Y",
    "NAV_RAIL_WIDTH",
    "NAV_RIGHT_PADDING",
    "NAV_TEXT_LEFT",
    "NAV_UPDATE_DOT_SIZE",
    "NAV_UTILITY_HEIGHT",
    "NAV_UTILITY_RADIUS",
    "NAV_UTILITY_SPACING",
    "NavigationButton",
    "NavigationDivider",
    "NavigationIconSpec",
    "blend_colors",
    "nav_divider_color",
    "neutral_hover_color",
    "neutral_press_color",
    "selected_fill_color",
    "selected_hover_color",
    "selected_press_color",
]
