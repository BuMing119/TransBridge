# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Workbench-aligned item delegate for ParaTranz cloud strings table."""

from __future__ import annotations

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from transbridge.converter.translation_entry import STAGE_HIDDEN
from transbridge.ui.foundation.adapters import DomainBrushes
from transbridge.ui.workbench.stage_row_paint import (
    DelegatePaletteWatch,
    StagePaintCache,
    item_color_group,
    monospace_font,
)
from transbridge.ui.workbench.stage_row_palette import TableStagePalette

from ._strings_common import COL_KEY, COL_TRANSLATION, EMPTY_TRANSLATION_ROLE, STAGE_ROLE


class ParaTranzStringsDelegate(QStyledItemDelegate):
    """Paint flat 7-stage tints, 3px left accent bars, monospace keys, and muted empty placeholders."""

    def __init__(self, parent=None, *, domain_brushes: DomainBrushes | None = None) -> None:
        super().__init__(parent)
        self._paint_cache = StagePaintCache()
        self._override_is_dark: bool | None = None
        self._palette_watch = DelegatePaletteWatch(self)
        self.set_domain_brushes(domain_brushes)

    def _prepare_palette(self, palette):
        self._paint_cache.prepare(palette, self._override_is_dark)

    def set_domain_brushes(self, domain_brushes: DomainBrushes | None) -> None:
        if domain_brushes is None:
            self._override_is_dark = None
        else:
            self._override_is_dark = domain_brushes.stage(0).background.color().lightness() < 128
        self._palette_watch.refresh()

    def stage_palette_for(self, option: QStyleOptionViewItem) -> TableStagePalette:
        return self._paint_cache.resolve(option.palette, item_color_group(option), self._override_is_dark).palette

    def initStyleOption(self, option: QStyleOptionViewItem, index) -> None:  # noqa: N802 - Qt override
        self._prepare_cell(option, index)

    def _prepare_cell(self, option, index):
        paints = self._paint_cache.resolve(option.palette, item_color_group(option), self._override_is_dark)
        super().initStyleOption(option, index)

        if index.column() == COL_KEY:
            option.font = monospace_font(option.font)
            option.textElideMode = Qt.TextElideMode.ElideMiddle

        stage = index.data(STAGE_ROLE)
        if isinstance(stage, int) and stage in paints.backgrounds:
            option.backgroundBrush = paints.backgrounds[stage]
        if stage == STAGE_HIDDEN:
            option.palette = paints.hidden_palette
        elif index.column() == COL_TRANSLATION and bool(index.data(EMPTY_TRANSLATION_ROLE)):
            option.font.setItalic(True)
            option.palette = paints.placeholder_palette
        return paints

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        stage = index.data(STAGE_ROLE)
        styled = QStyleOptionViewItem(option)
        paints = self._prepare_cell(styled, index)
        is_selected = bool(styled.state & QStyle.StateFlag.State_Selected)

        if not is_selected and styled.backgroundBrush.style() != Qt.BrushStyle.NoBrush:
            painter.fillRect(option.rect, styled.backgroundBrush)
        styled.backgroundBrush = paints.no_brush

        widget = styled.widget
        item_style = widget.style() if widget is not None else QApplication.style()
        item_style.drawControl(QStyle.ControlElement.CE_ItemViewItem, styled, painter, widget)

        if not is_selected:
            painter.save()
            painter.setPen(paints.separator)
            painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
            painter.restore()

        if index.column() == COL_KEY and isinstance(stage, int) and stage in paints.accents:
            painter.fillRect(
                QRect(option.rect.left(), option.rect.top(), 3, option.rect.height()), paints.accents[stage]
            )


__all__ = ["ParaTranzStringsDelegate"]
