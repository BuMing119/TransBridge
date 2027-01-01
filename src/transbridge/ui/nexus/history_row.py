# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compact history rows, using the start page's native list selection and palette."""

from datetime import datetime

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QFont, QIcon
from PyQt6.QtWidgets import QListWidgetItem, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from transbridge.application.nexus.contracts import ModPage
from transbridge.application.nexus.journal import ReleaseRecord
from transbridge.ui.foundation.components.review import literal_tooltip

STEPS = {"upload": "上传汉化包", "file": "发布文件", "changelog": "写入更新日志", "page": "更新汉化页面"}
STATES = {
    "done": ("已完成", "success"),
    "partial": ("部分完成", "warning"),
    "failed": ("失败", "error"),
    "cancelled": ("已取消", "neutral"),
    "unknown": ("待核实", "warning"),
    "sending": ("待核实", "warning"),
    "pending": ("未开始", "neutral"),
}
_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
_RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


def when(value: float) -> str:
    return datetime.fromtimestamp(value).strftime("%Y-%m-%d %H:%M")


def page_title(page: ModPage) -> str:
    return page.name.strip() or f"汉化页面 #{page.page_id}"


def outcome(record: ReleaseRecord) -> tuple[str, str]:
    if record.status == "done":
        return "已发布", "success"
    if record.status == "pending":
        return ("部分完成", "warning") if record.state("file") == "done" else ("未发布", "neutral")
    return STATES[record.status]


def history_item(record: ReleaseRecord) -> QListWidgetItem:
    plan = record.intent.plan()
    page = plan.selection.page
    status, _ = outcome(record)
    title = f"{page_title(page)} · {plan.metadata.name} {plan.metadata.version}"
    item = QListWidgetItem(title)
    item.setData(Qt.ItemDataRole.UserRole, record)
    item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{title}，{status}，{when(record.created_at)}")
    item.setToolTip(literal_tooltip(f"{page.name}（#{page.page_id}）\n{plan.metadata.name} {plan.metadata.version}"))
    return item


class HistoryRowDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index) -> QSize:  # noqa: N802 - Qt override
        return QSize(200, max(66, 2 * option.fontMetrics.height() + 24))

    def paint(self, painter, option, index) -> None:
        record = index.data(Qt.ItemDataRole.UserRole)
        if record is None:
            return
        plan = record.intent.plan()
        painter.save()
        painter.setClipRect(option.rect)
        background = QStyleOptionViewItem(option)
        self.initStyleOption(background, index)
        background.text = ""
        background.icon = QIcon()
        option.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, background, painter, option.widget)
        rect = option.rect.adjusted(14, 0, -14, 0)
        palette = option.palette
        status, tone = outcome(record)
        color = {
            "success": palette.linkVisited(),
            "error": palette.brightText(),
            "warning": palette.dark(),
            "neutral": palette.shadow(),
        }[tone].color()
        line = option.fontMetrics.height() + 2
        title = QRect(rect.left(), rect.center().y() - line - 1, rect.width(), line)
        status_width = option.fontMetrics.horizontalAdvance(status)
        painter.setPen(color)
        painter.drawText(title, _RIGHT, status)
        font = QFont(option.font)
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(palette.text().color())
        text = painter.fontMetrics().elidedText(
            page_title(plan.selection.page), Qt.TextElideMode.ElideRight, max(0, title.width() - status_width - 12)
        )
        painter.drawText(title, _LEFT, text)
        font.setWeight(QFont.Weight.Normal)
        if font.pointSizeF() > 0:
            font.setPointSizeF(max(8, font.pointSizeF() - 1))
        painter.setFont(font)
        painter.setPen(palette.shadow().color())
        subtitle = title.translated(0, line + 2)
        date = when(record.created_at)
        date_width = painter.fontMetrics().horizontalAdvance(date)
        painter.drawText(subtitle, _RIGHT, date)
        label = f"{plan.metadata.name} · {plan.metadata.version}"
        painter.drawText(
            subtitle,
            _LEFT,
            painter.fontMetrics().elidedText(
                label, Qt.TextElideMode.ElideMiddle, max(0, subtitle.width() - date_width - 12)
            ),
        )
        if index.row() + 1 < index.model().rowCount():
            painter.setPen(palette.mid().color())
            painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
        painter.restore()
