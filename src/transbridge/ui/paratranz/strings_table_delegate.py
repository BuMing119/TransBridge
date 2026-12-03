# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Workbench-aligned item delegate for ParaTranz cloud strings table."""

from __future__ import annotations

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QBrush, QFont, QFontDatabase, QPainter, QPalette, QPen
from PyQt6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from transbridge.converter.translation_entry import STAGE_HIDDEN
from transbridge.ui.foundation.adapters import DomainBrushes
from transbridge.ui.workbench.stage_row_palette import TableStagePalette, stage_palette_for_scheme

from ._strings_common import COL_KEY, COL_TRANSLATION, EMPTY_TRANSLATION_ROLE, STAGE_ROLE


class ParaTranzStringsDelegate(QStyledItemDelegate):
    """Paint flat 7-stage tints, 3px left accent bars, monospace keys, and muted empty placeholders."""

    def __init__(self, parent=None, *, domain_brushes: DomainBrushes | None = None) -> None:
        super().__init__(parent)
        self._override_is_dark: bool | None = None
        self.set_domain_brushes(domain_brushes)

    def set_domain_brushes(self, domain_brushes: DomainBrushes | None) -> None:
        if domain_brushes is None:
            self._override_is_dark = None
            return
        self._override_is_dark = domain_brushes.stage(0).background.color().lightness() < 128

    def stage_palette_for(self, option: QStyleOptionViewItem) -> TableStagePalette:
        if self._override_is_dark is not None:
            is_dark = self._override_is_dark
        else:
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

    def initStyleOption(self, option: QStyleOptionViewItem, index) -> None:  # noqa: N802 - Qt override
        super().initStyleOption(option, index)
        palette = self.stage_palette_for(option)

        if index.column() == COL_KEY:
            option.font = self._monospace_font(option.font)
            option.textElideMode = Qt.TextElideMode.ElideMiddle

        stage = index.data(STAGE_ROLE)
        style = palette.stages.get(stage) if isinstance(stage, int) else None
        if style is not None and style.row_background is not None:
            option.backgroundBrush = QBrush(style.row_background)

        if stage == STAGE_HIDDEN and style is not None and style.muted_text is not None:
            updated = QPalette(option.palette)
            updated.setBrush(QPalette.ColorRole.Text, QBrush(style.muted_text))
            option.palette = updated
        elif index.column() == COL_TRANSLATION and bool(index.data(EMPTY_TRANSLATION_ROLE)):
            italic_font = QFont(option.font)
            italic_font.setItalic(True)
            option.font = italic_font
            muted_brush = option.palette.brush(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
            updated = QPalette(option.palette)
            updated.setBrush(QPalette.ColorRole.Text, muted_brush)
            option.palette = updated

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        stage = index.data(STAGE_ROLE)
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        palette = self.stage_palette_for(styled)
        style = palette.stages.get(stage) if isinstance(stage, int) else None
        is_selected = bool(styled.state & QStyle.StateFlag.State_Selected)

        if not is_selected and styled.backgroundBrush.style() != Qt.BrushStyle.NoBrush:
            painter.fillRect(option.rect, styled.backgroundBrush)
        styled.backgroundBrush = QBrush()

        widget = styled.widget
        item_style = widget.style() if widget is not None else QApplication.style()
        item_style.drawControl(QStyle.ControlElement.CE_ItemViewItem, styled, painter, widget)

        if not is_selected:
            painter.save()
            painter.setPen(QPen(palette.row_separator, 1))
            painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
            painter.restore()

        if index.column() == COL_KEY and style is not None and style.accent_bar is not None:
            painter.fillRect(QRect(option.rect.left(), option.rect.top(), 3, option.rect.height()), style.accent_bar)


__all__ = ["ParaTranzStringsDelegate"]
