# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Shared stage row tinting, left accent bar, and field badge delegate for entry-editor tables."""

from __future__ import annotations

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QFontMetrics, QPainter
from PyQt6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from transbridge.converter.translation_entry import STAGE_HIDDEN
from transbridge.ui.workbench.stage_row_paint import (
    DelegatePaletteWatch,
    StagePaintCache,
    item_color_group,
    monospace_font,
)

from .models import STAGE_ROLE


class ContextTableStageDelegate(QStyledItemDelegate):
    """Paint Workbench-aligned 7-stage row colors and neutral field badges."""

    def __init__(self, parent=None, *, field_badge_column: int | None = 0) -> None:
        super().__init__(parent)
        self._field_badge_column = field_badge_column
        self._paint_cache = StagePaintCache()
        self._palette_watch = DelegatePaletteWatch(self)

    def _prepare_palette(self, palette):
        self._paint_cache.prepare(palette)

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # noqa: N802 - Qt override
        base = super().sizeHint(option, index)
        if index.column() != self._field_badge_column:
            return base
        text = index.data(Qt.ItemDataRole.DisplayRole)
        if not isinstance(text, str) or not text:
            return QSize(max(72, base.width()), base.height())
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        width = QFontMetrics(styled.font, styled.widget).horizontalAdvance(text) + 32
        return QSize(max(72, width), base.height())

    def initStyleOption(self, option: QStyleOptionViewItem, index) -> None:  # noqa: N802 - Qt override
        self._prepare_cell(option, index)

    def _prepare_cell(self, option, index):
        paints = self._paint_cache.resolve(option.palette, item_color_group(option))
        super().initStyleOption(option, index)
        if self._field_badge_column is None and not option.features & QStyleOptionViewItem.ViewItemFeature.WrapText:
            option.text = " ".join(option.text.splitlines())
        stage = index.data(STAGE_ROLE)
        if not isinstance(stage, int):
            return
        if index.column() == self._field_badge_column:
            option.font = monospace_font(option.font)

        if stage in paints.backgrounds:
            option.backgroundBrush = paints.backgrounds[stage]
        if stage == STAGE_HIDDEN:
            option.palette = paints.hidden_palette
        elif index.column() == self._field_badge_column:
            option.palette = paints.field_palette
        return paints

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        stage = index.data(STAGE_ROLE)
        if not isinstance(stage, int):
            super().paint(painter, option, index)
            return

        styled = QStyleOptionViewItem(option)
        paints = self._prepare_cell(styled, index)
        is_selected = bool(styled.state & QStyle.StateFlag.State_Selected)

        if not is_selected and styled.backgroundBrush.style() != Qt.BrushStyle.NoBrush:
            painter.fillRect(option.rect, styled.backgroundBrush)
        styled.backgroundBrush = paints.no_brush

        badge_text = styled.text if index.column() == self._field_badge_column else ""
        if badge_text:
            styled.text = ""
        widget = styled.widget
        item_style = widget.style() if widget is not None else QApplication.style()
        item_style.drawControl(QStyle.ControlElement.CE_ItemViewItem, styled, painter, widget)
        if badge_text:
            paints.paint_badge(painter, styled, stage, badge_text, styled.rect.adjusted(8, 5, -6, -5), is_selected)

        if not is_selected:
            painter.save()
            painter.setPen(paints.separator)
            painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
            painter.restore()

        if index.column() == 0 and stage in paints.accents:
            painter.fillRect(
                QRect(option.rect.left(), option.rect.top(), 3, option.rect.height()), paints.accents[stage]
            )


__all__ = ["ContextTableStageDelegate"]
