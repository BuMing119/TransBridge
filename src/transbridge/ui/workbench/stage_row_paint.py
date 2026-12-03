# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reusable Qt paint resources for views that display translation stages."""

from functools import lru_cache

from PyQt6.QtCore import QEvent, QMetaObject, QObject, QRect, Qt, pyqtSlot
from PyQt6.QtGui import QBrush, QFont, QFontDatabase, QFontMetrics, QPainter, QPalette, QPen
from PyQt6.QtWidgets import QAbstractItemView, QApplication, QStyle, QWidget

from transbridge.converter.translation_entry import STAGE_HIDDEN

from .stage_row_palette import stage_palette_for_scheme

_GROUPS = (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive, QPalette.ColorGroup.Disabled)
_PALETTE_EVENTS = frozenset((QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange, QEvent.Type.StyleChange))


class DelegatePaletteWatch(QObject):
    """Precompile colours as the view or its viewport adopts a palette."""

    def __init__(self, delegate):
        super().__init__(delegate)
        self._pending = False
        view = delegate.parent()
        if isinstance(view, QWidget):
            view.installEventFilter(self)
        if isinstance(view, QAbstractItemView):
            view.viewport().installEventFilter(self)
        self.refresh()

    def refresh(self):
        self._pending = False
        delegate = self.parent()
        view = delegate.parent()
        if isinstance(view, QWidget):
            delegate._prepare_palette(view.palette())
            if isinstance(view, QAbstractItemView):
                delegate._prepare_palette(view.viewport().palette())
        elif QApplication.instance() is not None:
            delegate._prepare_palette(QApplication.palette())

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        kind = event.type()
        if kind in _PALETTE_EVENTS and not self._pending:
            # Qt may still be iterating its widget list inside QApplication.setStyleSheet.
            # Building Python/Qt resources there can run cyclic GC and delete a sibling mid-iteration.
            self._pending = True
            QMetaObject.invokeMethod(self, "_flush", Qt.ConnectionType.QueuedConnection)
        elif kind == QEvent.Type.Paint and self._pending:
            self._flush()
        return False

    @pyqtSlot()
    def _flush(self):
        if self._pending:
            self.refresh()


def _palette_entry(cache, key):
    # Keep the view and viewport plus a few distinct style-option palettes.
    # In particular, a one-off custom option must not evict the standard paint resources.
    if key not in cache:
        if len(cache) >= 8:
            del cache[next(iter(cache))]
        cache[key] = {}
    return cache[key]


def monospace_font(base: QFont, *, smaller: bool = False) -> QFont:
    # QStyleOptionViewItem.font borrows the native option's lifetime. Cache only value keys.
    points, pixels = base.pointSizeF(), base.pixelSize()
    if smaller and points > 0:
        points = max(8.0, points - 1)
    elif smaller and pixels > 0:
        pixels = max(1, pixels - 1)
    return _monospace_font(points, pixels, base.bold())


@lru_cache(maxsize=32)
def _monospace_font(points: float, pixels: int, bold: bool) -> QFont:
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    if points > 0:
        font.setPointSizeF(points)
    elif pixels > 0:
        font.setPixelSize(pixels)
    font.setBold(bold)
    return font


def foreground_palette(base: QPalette, brush: QBrush) -> QPalette:
    result = QPalette(base)
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        result.setBrush(group, QPalette.ColorRole.Text, brush)
    return result


def item_color_group(option):
    if not option.state & QStyle.StateFlag.State_Enabled:
        return QPalette.ColorGroup.Disabled
    return option.palette.currentColorGroup()


class ItemPalettePaint:
    """Keep palette-derived pens and brushes for the finite roles used by one list delegate."""

    def __init__(self, roles):
        self._palettes = {}
        self._roles = roles

    def prepare(self, palette):
        for group in _GROUPS:
            for role, alpha in self._roles:
                self._resolve(palette, group, role, alpha)

    def pen(self, palette, group, role, *, alpha=None) -> QPen:
        return self._resolve(palette, group, role, alpha)[0]

    def brush(self, palette, group, role) -> QBrush:
        return self._resolve(palette, group, role, None)[1]

    def _resolve(self, palette, group, role, alpha):
        items = _palette_entry(self._palettes, palette.cacheKey())
        key = (group, role, alpha)
        if key not in items:
            if alpha is None:
                brush = palette.brush(group, role)
            else:
                color = palette.color(group, role)
                color.setAlpha(alpha)
                brush = QBrush(color)
            items[key] = (QPen(brush, 1), brush)
        return items[key]


class StageRowPaint:
    """Value objects for one palette and colour group. Devices still own font metrics."""

    def __init__(self, base: QPalette, is_dark: bool, group: QPalette.ColorGroup):
        self.palette = stage_palette_for_scheme(is_dark)
        self.backgrounds = {
            stage: QBrush(style.row_background)
            for stage, style in self.palette.stages.items()
            if style.row_background is not None
        }
        self.accents = {
            stage: QBrush(style.accent_bar)
            for stage, style in self.palette.stages.items()
            if style.accent_bar is not None
        }
        self.no_brush = QBrush()
        self.separator = QPen(self.palette.row_separator, 1)
        badge = self.palette.field_badge
        self.badge_fill = QBrush(badge.background)
        self.badge_border = QPen(badge.border, 1)
        self.badge_foreground = QPen(badge.foreground)
        self.hidden_pen = QPen(self.palette.stages[STAGE_HIDDEN].muted_text)
        self.disabled_pen = QPen(base.brush(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text), 1)
        self.highlighted_pen = QPen(base.brush(group, QPalette.ColorRole.HighlightedText), 1)
        overlay = base.color(group, QPalette.ColorRole.HighlightedText)
        overlay.setAlpha(38)
        self.selected_fill = QBrush(overlay)
        overlay.setAlpha(72)
        self.selected_border = QPen(overlay, 1)
        self.hidden_palette = foreground_palette(base, self.hidden_pen.brush())
        self.field_palette = foreground_palette(base, self.badge_foreground.brush())
        self.placeholder_palette = foreground_palette(base, self.disabled_pen.brush())

    def paint_badge(self, painter, styled, stage: int, text: str, available: QRect, selected: bool) -> None:
        if available.isEmpty():
            return
        metrics = QFontMetrics(styled.font, painter.device())
        pill = QRect(available)
        pill.setWidth(min(available.width(), metrics.horizontalAdvance(text) + 14))
        pill.moveLeft(available.x() + (available.width() - pill.width()) // 2)
        elided = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(0, pill.width() - 10))
        foreground = self.hidden_pen if stage == STAGE_HIDDEN else self.badge_foreground
        if not styled.state & QStyle.StateFlag.State_Enabled:
            foreground = self.disabled_pen
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setFont(styled.font)
        painter.setBrush(self.selected_fill if selected else self.badge_fill)
        painter.setPen(self.selected_border if selected else self.badge_border)
        painter.drawRoundedRect(pill, 5, 5)
        painter.setPen(self.highlighted_pen if selected else foreground)
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, elided)
        painter.restore()


class StagePaintCache:
    def __init__(self):
        self._palettes = {}

    def prepare(self, palette, dark=None):
        for group in _GROUPS:
            self.resolve(palette, group, dark)

    def resolve(self, palette: QPalette, group: QPalette.ColorGroup, dark: bool | None = None) -> StageRowPaint:
        key = (palette.cacheKey(), dark)
        groups = _palette_entry(self._palettes, key)
        if group not in groups:
            is_dark = (
                palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.Base).lightness() < 128
                if dark is None
                else dark
            )
            groups[group] = StageRowPaint(palette, is_dark, group)
        return groups[group]
