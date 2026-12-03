# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Two-line project card delegate with sync-target badge for ProjectListPanel."""

from __future__ import annotations

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QFont, QFontMetrics, QPalette
from PyQt6.QtWidgets import QApplication, QStyle, QStyledItemDelegate

from transbridge.ui.workbench.stage_row_paint import DelegatePaletteWatch, ItemPalettePaint, item_color_group

SUBTITLE_ROLE = Qt.ItemDataRole.UserRole + 1
SYNC_TARGET_ROLE = Qt.ItemDataRole.UserRole + 2


class ProjectItemDelegate(QStyledItemDelegate):
    """Render project name, optional sync-target badge, and language/member subtitle."""

    def __init__(self, parent=None):
        super().__init__(parent)
        role = QPalette.ColorRole
        self._colors = ItemPalettePaint((
            (role.Text, None),
            (role.Link, None),
            (role.Light, None),
            (role.Shadow, None),
            (role.Mid, 90),
        ))
        self._palette_watch = DelegatePaletteWatch(self)
        self._base_font = None

    def _prepare_palette(self, palette):
        self._colors.prepare(palette)

    def _prepare_fonts(self, base: QFont):
        if self._base_font == base:
            return
        self._base_font = QFont(base)
        self._bold = QFont(base)
        self._bold.setWeight(QFont.Weight.DemiBold)
        self._subtitle = QFont(base)
        if base.pointSizeF() > 0:
            self._subtitle.setPointSizeF(max(9.0, base.pointSizeF() - 1.0))
        elif base.pixelSize() > 0:
            self._subtitle.setPixelSize(max(1, base.pixelSize() - 1))

    def paint(self, painter, option, index) -> None:
        display_option = option.__class__(option)
        self.initStyleOption(display_option, index)
        display_option.text = ""
        widget = option.widget
        item_style = widget.style() if widget is not None else QApplication.style()
        item_style.drawControl(QStyle.ControlElement.CE_ItemViewItem, display_option, painter, widget)

        painter.save()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        palette = option.palette
        group = item_color_group(option)
        link_pen = self._colors.pen(palette, group, QPalette.ColorRole.Link)
        rect = option.rect.adjusted(10, 7, -10, -7)
        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        subtitle = str(index.data(SUBTITLE_ROLE) or "")
        is_sync_target = bool(index.data(SYNC_TARGET_ROLE))

        if selected:
            painter.setRenderHint(painter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._colors.brush(palette, group, QPalette.ColorRole.Link))
            accent = QRect(option.rect.left() + 2, option.rect.top() + 8, 3, max(0, option.rect.height() - 16))
            painter.drawRoundedRect(accent, 1.5, 1.5)

        self._prepare_fonts(option.font)
        title_font = self._bold if selected or is_sync_target else self._base_font
        title_fm = QFontMetrics(title_font, painter.device())
        sub_font = self._subtitle
        sub_fm = QFontMetrics(sub_font, painter.device())
        top_height = max(0, min(rect.height(), (rect.height() - 2 + title_fm.height() - sub_fm.height()) // 2))
        title_rect = QRect(rect.x(), rect.y(), max(0, rect.width()), top_height)

        painter.setFont(title_font)
        painter.setPen(link_pen if selected else self._colors.pen(palette, group, QPalette.ColorRole.Text))
        painter.drawText(
            title_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title_fm.elidedText(name, Qt.TextElideMode.ElideMiddle, title_rect.width()),
        )

        sub_y = rect.y() + top_height + 2
        sub_height = max(0, rect.bottom() - sub_y + 1)
        badge_rect = QRect()
        sub_right = rect.right()

        if is_sync_target and sub_height > 0:
            badge_text = "同步目标"
            badge_w = sub_fm.horizontalAdvance(badge_text) + 12
            badge_h = min(sub_height, sub_fm.height() + 4)
            badge_y = sub_y + max(0, (sub_height - badge_h) // 2)
            badge_rect = QRect(rect.right() - badge_w + 1, badge_y, badge_w, badge_h)
            sub_right = badge_rect.left() - 6

        if subtitle and sub_height > 0:
            sub_rect = QRect(rect.x(), sub_y, max(0, sub_right - rect.x() + 1), sub_height)
            painter.setFont(sub_font)
            painter.setPen(self._colors.pen(palette, group, QPalette.ColorRole.Shadow))
            painter.drawText(
                sub_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                sub_fm.elidedText(subtitle, Qt.TextElideMode.ElideRight, sub_rect.width()),
            )

        if is_sync_target and badge_rect.isValid():
            painter.setRenderHint(painter.RenderHint.Antialiasing)
            painter.setPen(link_pen)
            painter.setBrush(self._colors.brush(palette, group, QPalette.ColorRole.Light))
            painter.drawRoundedRect(badge_rect, 5, 5)
            painter.setFont(sub_font)
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, "同步目标")

        if not selected:
            painter.setPen(self._colors.pen(palette, group, QPalette.ColorRole.Mid, alpha=90))
            painter.drawLine(
                option.rect.left() + 10, option.rect.bottom(), option.rect.right() - 10, option.rect.bottom()
            )
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        self._prepare_fonts(option.font)
        title_h = QFontMetrics(option.font, option.widget).height()
        sub_h = QFontMetrics(self._subtitle, option.widget).height()
        return QSize(0, max(54, title_h + sub_h + 22))


__all__ = ["ProjectItemDelegate", "SUBTITLE_ROLE", "SYNC_TARGET_ROLE"]
