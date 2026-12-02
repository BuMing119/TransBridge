# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Render native catalog items with the saved source and translation summary."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QDateTime, QRect, QSize, Qt
from PyQt6.QtGui import QFont, QFontMetrics, QIcon, QPainter
from PyQt6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from .start_translation_progress import paint_stage_track

if TYPE_CHECKING:
    from .start_center import RecentProjectViewState

PROJECT_ROLE = int(Qt.ItemDataRole.UserRole) + 4
_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
_RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


def project_summary(project: RecentProjectViewState) -> str:
    if not project.available:
        return project.reason
    details = []
    if project.total is not None:
        details.append(f"{project.total:,} 条原文")
    if project.updated_at:
        edited = QDateTime.fromString(project.updated_at, Qt.DateFormat.ISODate)
        if edited.isValid():
            details.append(edited.toLocalTime().date().toString(Qt.DateFormat.ISODate))
    return " · ".join(details)


def progress_percent(project: RecentProjectViewState) -> int | None:
    if not project.available or not project.total or project.translated is None:
        return None
    if project.translated == project.total:
        return 100
    return min(99, round(100 * project.translated / project.total))


class ProjectRowDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index) -> QSize:  # noqa: N802 - Qt override
        return QSize(200, max(64, 2 * option.fontMetrics.height() + 22))

    def paint(self, painter, option, index) -> None:
        project = index.data(PROJECT_ROLE)
        if project is None:
            return
        painter.save()
        painter.setClipRect(option.rect)
        background = QStyleOptionViewItem(option)
        self.initStyleOption(background, index)
        background.text = ""
        background.icon = QIcon()
        option.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, background, painter, option.widget)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(14, 0, -14, 0)
        palette = option.palette
        percent = progress_percent(project)
        accent_brush = palette.linkVisited() if percent == 100 else palette.link()
        if not project.available:
            accent_brush = palette.shadow()
        tile = QRect(rect.left(), rect.center().y() - 17, 35, 35)
        tint = accent_brush.color()
        tint.setAlpha(23)
        self._round_rect(painter, tile, tint, 9)
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if icon is not None:
            icon.paint(painter, tile.adjusted(8, 8, -8, -8))
        rect.setLeft(tile.right() + 12)

        font = QFont(option.font)
        secondary = QFont(font)
        if secondary.pointSizeF() > 0:
            secondary.setPointSizeF(max(8, secondary.pointSizeF() - 1))
        painter.setFont(secondary)
        if percent is not None and rect.width() >= 230:
            progress = QRect(rect.right() - 85, rect.center().y() - 16, 86, 33)
            self._progress(painter, progress, percent, accent_brush.color(), palette, project)
            rect.setRight(progress.left() - 16)

        summary = project_summary(project)
        # If space is tight, keep the file visible on the second line.
        show_chip = bool(project.source_name) and rect.width() >= 230
        if not show_chip and project.source_name:
            summary = " · ".join(filter(None, (project.source_name, summary)))
        line = option.fontMetrics.height() + 2
        top = rect.center().y() - line if summary else rect.center().y() - line // 2
        title = QRect(rect.left(), top, rect.width(), line)
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        fm = QFontMetrics(font)
        title_width = title.width()
        if show_chip:
            title_width = max(title.width() // 2, title.width() - 128)
        text = fm.elidedText(project.name, Qt.TextElideMode.ElideRight, max(0, title_width))
        painter.setPen(palette.text().color())
        painter.drawText(title, _LEFT, text)
        painter.setFont(secondary)
        if show_chip:
            chip = title.adjusted(fm.horizontalAdvance(text) + 8, 0, 0, 0)
            chip.setWidth(min(chip.width(), painter.fontMetrics().horizontalAdvance(project.source_name) + 12))
            self._round_rect(painter, chip, palette.midlight().color(), 4)
            painter.setPen(palette.shadow().color())
            text = painter.fontMetrics().elidedText(project.source_name, Qt.TextElideMode.ElideRight, chip.width() - 12)
            painter.drawText(chip.adjusted(6, 0, -6, 0), _LEFT, text)
        if summary:
            painter.setPen(palette.shadow().color())
            text = painter.fontMetrics().elidedText(summary, Qt.TextElideMode.ElideRight, rect.width())
            painter.drawText(title.translated(0, line + 2), _LEFT, text)
        if index.row() + 1 < index.model().rowCount():
            painter.setPen(palette.mid().color())
            painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
        painter.restore()

    @staticmethod
    def _round_rect(painter, rect, color, radius):
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(rect, radius, radius)

    def _progress(self, painter, rect, percent, accent, palette, project):
        label = "已完成" if percent == 100 else f"{percent}%"
        painter.setPen(accent if percent == 100 else palette.shadow().color())
        painter.drawText(rect.adjusted(0, 0, 0, -11), _RIGHT, label)
        track = QRect(rect.left(), rect.bottom() - 7, rect.width(), 5)
        paint_stage_track(
            painter, track, palette, project.total, project.translated, project.proofread, project.questionable
        )
