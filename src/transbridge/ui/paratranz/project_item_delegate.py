# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Two-line project card delegate with sync-target badge for ProjectListPanel."""

from __future__ import annotations

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QFont, QPalette
from PyQt6.QtWidgets import QApplication, QStyle, QStyledItemDelegate

SUBTITLE_ROLE = Qt.ItemDataRole.UserRole + 1
SYNC_TARGET_ROLE = Qt.ItemDataRole.UserRole + 2


class ProjectItemDelegate(QStyledItemDelegate):
    """Render project name, optional sync-target badge, and language/member subtitle."""

    def paint(self, painter, option, index) -> None:
        display_option = option.__class__(option)
        self.initStyleOption(display_option, index)
        display_option.text = ""
        QApplication.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, display_option, painter)

        painter.save()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        palette = option.palette
        rect = option.rect.adjusted(8, 4, -8, -4)
        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        subtitle = str(index.data(SUBTITLE_ROLE) or "")
        is_sync_target = bool(index.data(SYNC_TARGET_ROLE))

        top_height = max(option.fontMetrics.height(), rect.height() * 11 // 20)
        badge_rect = QRect()
        title_right = rect.right()
        sub_font = QFont(option.font)
        sub_font.setPointSizeF(max(8.0, option.font.pointSizeF() - 1.5))

        if is_sync_target:
            badge_text = "同步目标"
            painter.setFont(sub_font)
            badge_fm = painter.fontMetrics()
            badge_w = badge_fm.horizontalAdvance(badge_text) + 12
            badge_h = min(top_height, badge_fm.height() + 4)
            badge_y = rect.y() + max(0, (top_height - badge_h) // 2)
            badge_rect = QRect(rect.right() - badge_w + 1, badge_y, badge_w, badge_h)
            title_right = badge_rect.left() - 6

        title_rect = QRect(rect.x(), rect.y(), max(0, title_right - rect.x() + 1), top_height)
        title_font = QFont(option.font)
        if selected or is_sync_target:
            title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(palette.color(QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text))
        painter.drawText(
            title_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, title_rect.width()),
        )

        if is_sync_target and badge_rect.isValid():
            painter.setRenderHint(painter.RenderHint.Antialiasing)
            painter.setPen(palette.color(QPalette.ColorRole.Link))
            painter.setBrush(palette.brush(QPalette.ColorRole.Light))
            painter.drawRoundedRect(badge_rect, 6, 6)
            painter.setFont(sub_font)
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, "同步目标")

        if subtitle:
            sub_rect = QRect(rect.x(), rect.y() + top_height, rect.width(), max(0, rect.height() - top_height))
            painter.setFont(sub_font)
            painter.setPen(palette.color(QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Shadow))
            painter.drawText(
                sub_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                painter.fontMetrics().elidedText(subtitle, Qt.TextElideMode.ElideRight, sub_rect.width()),
            )
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        height = max(40, option.fontMetrics.height() * 2 + 12)
        return QSize(0, height)


__all__ = ["ProjectItemDelegate", "SUBTITLE_ROLE", "SYNC_TARGET_ROLE"]
