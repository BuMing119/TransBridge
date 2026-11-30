# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Size the source list to its contents and draw per-source stage progress."""

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QSizePolicy, QStyledItemDelegate, QStyleOptionViewItem, QTreeWidget


class _StageProgressDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        fraction = index.data(Qt.ItemDataRole.UserRole)
        if fraction is None:
            super().paint(painter, option, index)
            return
        text_option = QStyleOptionViewItem(option)
        text_option.rect.adjust(0, 0, 0, -3)
        super().paint(painter, text_option, index)
        track = QRect(option.rect.left() + 3, option.rect.bottom() - 2, max(0, option.rect.width() - 6), 2)
        painter.fillRect(track, option.palette.brush(QPalette.ColorRole.Mid))
        track.setWidth(round(track.width() * fraction))
        painter.fillRect(track, option.palette.brush(QPalette.ColorRole.Highlight))


class SourceProgressTable(QTreeWidget):
    """Reserve space for actual sources, with scrolling for large projects."""

    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setUniformRowHeights(True)
        self.setItemDelegateForColumn(2, _StageProgressDelegate(self))

    def sizeHint(self):
        row_height = self.sizeHintForRow(0)
        if row_height <= 0:
            row_height = self.fontMetrics().height() + 8
        rows = min(max(self.topLevelItemCount(), 1), 6)
        height = self.header().sizeHint().height() + rows * row_height + 2 * self.frameWidth()
        if self.horizontalScrollBar().isVisible():
            height += self.horizontalScrollBar().sizeHint().height()
        return QSize(super().sizeHint().width(), height)

    def minimumSizeHint(self):
        return QSize(0, self.sizeHint().height())
