# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Animated update action; network work remains owned by UpdateController."""

from PyQt6.QtCore import QEasingCurve, QEvent, QRectF, QSize, Qt, QVariantAnimation
from PyQt6.QtGui import QFont, QPainter, QPalette, QPen
from PyQt6.QtWidgets import QSizePolicy, QToolButton

from transbridge.ui.foundation.tabler_icons import tabler_icon, tabler_pixmap
from transbridge.ui.shell.navigation_button import (
    NAV_ICON_LEFT,
    NAV_ICON_SIZE,
    NAV_RIGHT_PADDING,
    NAV_TEXT_LEFT,
    NAV_UPDATE_DOT_SIZE,
    NAV_UTILITY_HEIGHT,
    NAV_UTILITY_RADIUS,
    blend_colors,
    neutral_hover_color,
    neutral_press_color,
    selected_fill_color,
    selected_hover_color,
    selected_press_color,
)


class UpdateButton(QToolButton):
    """Animate paint values without changing layout or rebuilding SVGs per frame."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._checking = False
        self._available = False
        self._version: str | None = None
        self.setObjectName("tbCheckUpdateButton")
        self.setProperty("tbNavIntent", True)
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setIconSize(QSize(NAV_ICON_SIZE, NAV_ICON_SIZE))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._hover = self._animation(180)
        self._press = self._animation(100)
        self._rotation = self._animation(1000)
        self._rotation.setEasingCurve(QEasingCurve.Type.Linear)
        self._rotation.setEndValue(360.0)
        self._rotation.setLoopCount(-1)
        self.pressed.connect(lambda: self._transition(self._press, 1.0))
        self.released.connect(lambda: self._transition(self._press, 0.0))
        self._sync_state()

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

    def set_available(self, available: bool, version: str | None = None) -> None:
        self._available, self._version = available, version
        self.setProperty("tbUpdateAvailable", available)
        self._sync_state()

    def set_checking(self, checking: bool) -> None:
        if self._checking == checking:
            return
        self._checking = checking
        self.setEnabled(not checking)
        self._sync_state()
        if checking and self.isVisible():
            self._rotation.start()
        else:
            self._rotation.stop()
            self._rotation.setCurrentTime(0)

    def _sync_state(self) -> None:
        label = "正在检查…" if self._checking else "发现新版本" if self._available else "检查更新"
        detail = (
            f"TransBridge v{self._version} 可用，点击查看更新"
            if self._available and self._version and not self._checking
            else label
        )
        self.setText(label)
        self.setAccessibleName(label)
        self.setAccessibleDescription(detail)
        self.setToolTip(detail)
        self.refresh_icons()

    def refresh_icons(self) -> None:
        icon_id = "download" if self._available and not self._checking else "refresh"
        palette = QPalette(self.palette())
        palette.setCurrentColorGroup(QPalette.ColorGroup.Active)
        icon = tabler_icon(self, icon_id, NAV_ICON_SIZE, palette=palette)
        self.setIcon(icon)
        # Keep supersampled pixmaps for smooth subpixel rotation on all screens.
        dpr = max(2.0, self.devicePixelRatioF())
        self._muted_icon = tabler_pixmap(icon_id, NAV_ICON_SIZE, palette.color(QPalette.ColorRole.Shadow), dpr=dpr)
        self._normal_icon = tabler_pixmap(icon_id, NAV_ICON_SIZE, palette.color(QPalette.ColorRole.Text), dpr=dpr)
        self._accent_icon = tabler_pixmap(icon_id, NAV_ICON_SIZE, palette.color(QPalette.ColorRole.Link), dpr=dpr)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        labels = ("检查更新", "正在检查…", "发现新版本")
        width = max(self.fontMetrics().horizontalAdvance(label) for label in labels)
        total_width = NAV_TEXT_LEFT + width + int(NAV_UPDATE_DOT_SIZE) + 8 + NAV_RIGHT_PADDING
        return QSize(total_width, max(NAV_UTILITY_HEIGHT, self.fontMetrics().height() + 10))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.sizeHint()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().enterEvent(event)
        if self.isEnabled():
            self._transition(self._hover, 1.0)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().leaveEvent(event)
        self._transition(self._hover, 0.0)

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if not hasattr(self, "_hover"):
            return
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            self._transition(self._hover, 0.0)
            self._transition(self._press, 0.0)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.EnabledChange):
            self.refresh_icons()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt override
        for animation in (self._hover, self._press, self._rotation):
            animation.stop()
            animation.setCurrentTime(0)
        for animation in (self._hover, self._press):
            animation.setStartValue(0.0)
            animation.setEndValue(0.0)
        super().hideEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self.refresh_icons()
        if self._checking:
            self._rotation.start()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        del event
        hover = float(self._hover.currentValue())
        press = float(self._press.currentValue())
        palette = self.palette()
        group = QPalette.ColorGroup.Active if self.isEnabled() or self._checking else QPalette.ColorGroup.Disabled
        muted = palette.color(group, QPalette.ColorRole.Shadow)
        normal = palette.color(group, QPalette.ColorRole.Text)
        accent = palette.color(group, QPalette.ColorRole.Link)
        show_available = self._available and not self._checking
        emphasis = max(hover, press)

        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        bounds = QRectF(self.rect())

        if show_available:
            background = blend_colors(selected_fill_color(palette), selected_hover_color(palette), hover)
            if press > 0.0:
                background = blend_colors(background, selected_press_color(palette), press)
        else:
            background = blend_colors(neutral_hover_color(palette), neutral_press_color(palette), press)
            background.setAlphaF(emphasis)

        if background.alphaF() > 0.0:
            painter.setBrush(background)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(bounds, NAV_UTILITY_RADIUS, NAV_UTILITY_RADIUS)

        if self.hasFocus() and self.isEnabled():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(accent, 1.5))
            painter.drawRoundedRect(bounds.adjusted(1.0, 1.0, -1.0, -1.0), NAV_UTILITY_RADIUS, NAV_UTILITY_RADIUS)

        icon_bounds = QRectF(
            NAV_ICON_LEFT,
            (self.height() - NAV_ICON_SIZE) / 2.0,
            NAV_ICON_SIZE,
            NAV_ICON_SIZE,
        )
        painter.save()
        painter.translate(icon_bounds.center())
        if self._checking:
            painter.rotate(self._rotation.currentValue())
        half_icon = NAV_ICON_SIZE / 2.0
        target = QRectF(-half_icon, -half_icon, NAV_ICON_SIZE, NAV_ICON_SIZE)
        if not self.isEnabled() and not self._checking:
            painter.setOpacity(0.4)
            painter.drawPixmap(target, self._muted_icon, QRectF(self._muted_icon.rect()))
        elif self._checking or show_available:
            painter.drawPixmap(target, self._accent_icon, QRectF(self._accent_icon.rect()))
        else:
            for pixmap, opacity in ((self._muted_icon, 1.0 - emphasis), (self._normal_icon, emphasis)):
                if opacity > 0.0:
                    painter.setOpacity(opacity)
                    painter.drawPixmap(target, pixmap, QRectF(pixmap.rect()))
        painter.restore()

        font = QFont(self.font())
        font.setWeight(QFont.Weight.Medium if show_available else QFont.Weight.Normal)
        painter.setFont(font)
        foreground = accent if (self._checking or show_available) else blend_colors(muted, normal, emphasis)
        painter.setPen(foreground)
        dot_reserve = (NAV_UPDATE_DOT_SIZE + 8.0) if show_available else 0.0
        text_bounds = QRectF(
            NAV_TEXT_LEFT,
            0.0,
            max(0.0, self.width() - NAV_TEXT_LEFT - NAV_RIGHT_PADDING - dot_reserve),
            self.height(),
        )
        painter.drawText(text_bounds, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())

        if show_available:
            dot_x = self.width() - NAV_RIGHT_PADDING - NAV_UPDATE_DOT_SIZE
            dot_y = (self.height() - NAV_UPDATE_DOT_SIZE) / 2.0
            painter.setBrush(accent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QRectF(dot_x, dot_y, NAV_UPDATE_DOT_SIZE, NAV_UPDATE_DOT_SIZE))

        painter.end()
