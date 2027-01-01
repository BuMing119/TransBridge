# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""File selection affordances for the two path columns, without a widget per cell."""

from PyQt6.QtCore import QEvent, QModelIndex, QRect, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QPainter
from PyQt6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from transbridge.ui.foundation.tabler_icons import tabler_icon


class FileCellDelegate(QStyledItemDelegate):
    browse = pyqtSignal(QModelIndex)

    def __init__(self, table):
        super().__init__(table)
        self._menu = tabler_icon(table, "chevron-down", 16)
        self._browse = tabler_icon(table, "dots", 16)

    @staticmethod
    def button_rect(rect: QRect) -> QRect:
        width = min(rect.width(), max(28, rect.height()))
        return QRect(rect.right() - width, rect.top() + 2, width - 2, rect.height() - 4)

    def paint(self, painter, option, index):
        pair = index.model().pair_at(index.row())
        if not index.column() and pair.blocked:
            super().paint(painter, option, index)
            return
        rect = self.button_rect(option.rect)
        cell = QStyleOptionViewItem(option)
        cell.rect.setRight(rect.left() - 1)
        super().paint(painter, cell, index)
        icon = self._menu if not index.column() and pair.candidates else self._browse
        mode = QIcon.Mode.Normal if option.state & QStyle.StateFlag.State_Enabled else QIcon.Mode.Disabled
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(option.palette.button())
        painter.setPen(option.palette.mid().color())
        painter.drawRoundedRect(rect.adjusted(0, 1, -1, -2), 4, 4)
        icon.paint(painter, rect, Qt.AlignmentFlag.AlignCenter, mode)
        painter.restore()

    def editorEvent(self, event, model, option, index):  # noqa: N802 - Qt override
        if (
            event.type() == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.LeftButton
            and self.button_rect(option.rect).contains(event.position().toPoint())
            and (index.column() or not model.pair_at(index.row()).blocked)
        ):
            self.browse.emit(index)
            return True
        return super().editorEvent(event, model, option, index)
