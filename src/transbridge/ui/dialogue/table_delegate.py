# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Shared stage row tinting, left accent bar, and field badge delegate for entry-editor tables."""

from __future__ import annotations

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QFontDatabase, QFontMetrics, QPainter, QPalette, QPen
from PyQt6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from transbridge.converter.translation_entry import STAGE_HIDDEN
from transbridge.ui.workbench.stage_row_palette import TableStagePalette, stage_palette_for_scheme

from .models import STAGE_ROLE


class ContextTableStageDelegate(QStyledItemDelegate):
    """Paint Workbench-aligned 7-stage row colors and neutral field badges."""

    @staticmethod
    def _stage_palette_for(option: QStyleOptionViewItem) -> TableStagePalette:
        is_dark = option.palette.color(QPalette.ColorRole.Base).lightness() < 128
        return stage_palette_for_scheme(is_dark)

    @staticmethod
    def _monospace_font(base_font: QFont) -> QFont:
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        point_size = base_font.pointSizeF()
        if point_size > 0:
            mono.setPointSizeF(point_size)
        mono.setBold(base_font.bold())
        return mono

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # noqa: N802 - Qt override
        base = super().sizeHint(option, index)
        if index.column() != 0:
            return base
        text = index.data(Qt.ItemDataRole.DisplayRole)
        if not isinstance(text, str) or not text:
            return QSize(max(72, base.width()), base.height())
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        width = QFontMetrics(styled.font).horizontalAdvance(text) + 32
        return QSize(max(72, width), base.height())

    def initStyleOption(self, option: QStyleOptionViewItem, index) -> None:  # noqa: N802 - Qt override
        super().initStyleOption(option, index)
        stage = index.data(STAGE_ROLE)
        if not isinstance(stage, int):
            return
        if index.column() == 0:
            option.font = self._monospace_font(option.font)

        palette = self._stage_palette_for(option)
        style = palette.stages.get(stage)
        if style is not None and style.row_background is not None:
            option.backgroundBrush = QBrush(style.row_background)

        if stage == STAGE_HIDDEN and style is not None and style.muted_text is not None:
            updated = QPalette(option.palette)
            updated.setBrush(QPalette.ColorRole.Text, QBrush(style.muted_text))
            option.palette = updated
        elif index.column() == 0:
            updated = QPalette(option.palette)
            updated.setBrush(QPalette.ColorRole.Text, QBrush(palette.field_badge.foreground))
            option.palette = updated

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        stage = index.data(STAGE_ROLE)
        if not isinstance(stage, int):
            super().paint(painter, option, index)
            return

        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        palette = self._stage_palette_for(styled)
        style = palette.stages.get(stage)
        is_selected = bool(styled.state & QStyle.StateFlag.State_Selected)

        if not is_selected and styled.backgroundBrush.style() != Qt.BrushStyle.NoBrush:
            painter.fillRect(option.rect, styled.backgroundBrush)
        styled.backgroundBrush = QBrush()

        badge_text = styled.text if index.column() == 0 else ""
        if badge_text:
            styled.text = ""
        widget = styled.widget
        item_style = widget.style() if widget is not None else QApplication.style()
        item_style.drawControl(QStyle.ControlElement.CE_ItemViewItem, styled, painter, widget)
        if badge_text:
            self._paint_field_badge(painter, styled, palette, style, badge_text, is_selected=is_selected)

        if not is_selected:
            painter.save()
            painter.setPen(QPen(palette.row_separator, 1))
            painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
            painter.restore()

        if index.column() == 0 and style is not None and style.accent_bar is not None:
            painter.fillRect(QRect(option.rect.left(), option.rect.top(), 3, option.rect.height()), style.accent_bar)

    @staticmethod
    def _paint_field_badge(
        painter: QPainter,
        styled: QStyleOptionViewItem,
        palette: TableStagePalette,
        style,
        text: str,
        *,
        is_selected: bool,
    ) -> None:
        badge = palette.field_badge
        available = styled.rect.adjusted(8, 5, -6, -5)
        if available.width() <= 0 or available.height() <= 0:
            return
        metrics = QFontMetrics(styled.font)
        width = min(available.width(), metrics.horizontalAdvance(text) + 14)
        pill = QRect(available)
        pill.setWidth(max(0, width))
        pill.moveLeft(available.x() + max(0, (available.width() - pill.width()) // 2))
        elided = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(0, pill.width() - 10))
        if is_selected:
            fill = QColor(255, 255, 255, 38)
            border = QColor(255, 255, 255, 72)
            text_color = styled.palette.color(QPalette.ColorRole.HighlightedText)
        else:
            fill = badge.background
            border = badge.border
            text_color = style.muted_text if style is not None and style.muted_text is not None else badge.foreground
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setFont(styled.font)
        painter.setBrush(fill)
        painter.setPen(QPen(border, 1))
        painter.drawRoundedRect(pill, 5, 5)
        painter.setPen(text_color)
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, elided)
        painter.restore()


__all__ = ["ContextTableStageDelegate"]
