# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Lazy review tables, filtered by stable source index across asynchronous searches."""

from __future__ import annotations

from PyQt6.QtCore import QAbstractTableModel, QEvent, QModelIndex, Qt
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QAbstractItemView, QHeaderView, QTableView

from transbridge.ui.foundation.components.review import literal_tooltip
from transbridge.ui.foundation.tabler_icons import tabler_icon
from transbridge.ui.tools.terminology.row_search import RowMatches, SearchDocument

SOURCES = {
    "old": "沿用旧译",
    "dictionary": "词典",
    "pending": "未翻译",
    "inferred": "核对旧译",
    "changed": "原文变化",
    "conflict": "多种译文",
    "ai": "AI 翻译",
    "manual": "已确认",
    "keep": "保留原文",
    "failed": "翻译失败",
    "skipped": "已跳过",
    "history": "以前的翻译",
}

_REASONS = {
    "fomod-reference-or-directory": "安装界面或关联图片",
    "plugin-essential": "插件",
    "plugin-strings": "插件配套字符串",
    "outside-plugin-scope": "仅打包插件和配套字符串",
    "installer-metadata": "安装包信息",
    "installer-image": "安装界面图片",
    "outside-installer-scope": "仅打包安装界面",
    "game-data-policy": "游戏资源",
    "extension-keep-policy": "按文件类型保留",
    "extension-strip-policy": "按文件类型排除",
    "unknown-default-keep": "其他文件",
}


def describe_source(row) -> str:
    if row.kind == "pair":
        return {"manual": "已选择", "keep": "跳过"}.get(row.source, "选旧插件")
    return SOURCES.get(row.source, "其他")


def search_row(row) -> SearchDocument:
    return SearchDocument(
        (
            row.original,
            row.translation,
            row.path,
            row.previous_original,
            row.context,
            row.reference,
            *row.candidates,
        ),
        ("review" if row.needs_review else "", "pair" if row.kind == "pair" else row.source, row.kind),
    )


def file_cells(item) -> tuple[str, ...]:
    reason = item["reason"]
    if reason.startswith("directory-rule:"):
        reason = "目录规则 · " + reason.split(":")[1]
    return (
        "打包" if item["action"] == "keep" else "不打包",
        item["path"],
        _REASONS.get(reason, reason if "目录规则" in reason else "其他文件"),
        file_size(item["size"]),
    )


def file_size(size):
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:,} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


class ReviewTable(QTableView):
    def __init__(self, parent, *, entries):
        super().__init__(parent)
        self._entries = entries
        self._icons = {}
        self._size_rows()

    def changeEvent(self, event):  # noqa: N802 - Qt
        super().changeEvent(event)
        if event.type() in {QEvent.Type.PaletteChange, QEvent.Type.DevicePixelRatioChange}:
            self._icons.clear()
        if event.type() == QEvent.Type.FontChange:
            self._size_rows()

    def _size_rows(self):
        self.verticalHeader().setDefaultSectionSize(max(36, self.fontMetrics().height() + 16))

    def resizeEvent(self, event):  # noqa: N802 - Qt
        super().resizeEvent(event)
        if not self.model() or self.model().columnCount() < 4:
            return
        em = self.fontMetrics().horizontalAdvance("字")
        width = self.viewport().width()
        status_width = 4 * em + 44
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(0, status_width)
        if self._entries:
            self.setColumnHidden(1, width < status_width + 26 * em)
        else:
            self.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
            self.setColumnWidth(3, status_width)

    def status_icon(self, status):
        if status not in self._icons:
            icon, semantic = {
                "核对旧译": ("help-circle", "accent"),
                "原文变化": ("refresh", "accent"),
                "选旧插件": ("package", "accent"),
                "多种译文": ("list-details", "accent"),
                "翻译失败": ("alert-triangle", "navigation"),
                "格式有误": ("alert-triangle", "navigation"),
                "AI 翻译": ("sparkles", "accent"),
                "等待 AI": ("sparkles", "navigation"),
                "词典": ("book", "accent"),
                "未翻译": ("circle-dashed", "navigation"),
                "不打包": ("minus", "navigation"),
                "已跳过": ("minus", "navigation"),
                "保留原文": ("minus", "navigation"),
                "跳过": ("minus", "navigation"),
            }.get(status, ("circle-check", "success"))
            self._icons[status] = tabler_icon(self, icon, 16, semantic=semantic)
        return self._icons[status]


def review_table(parent, *, multiple=False):
    table = ReviewTable(parent, entries=multiple)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    if not multiple:
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setWordWrap(False)
    table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return table


class ReviewTableModel(QAbstractTableModel):
    def __init__(self, parent, headers, rows, cells):
        super().__init__(parent)
        self._headers = headers
        self._rows = rows
        self._cells = cells
        self._matches = RowMatches.all(len(rows))

    def replace_matches(self, matches: RowMatches):
        if self._matches != matches:
            self.beginResetModel()
            self._matches = matches
            self.endResetModel()

    def item(self, position):
        return self._rows[self._matches.rows[position]]

    def refresh(self):
        if self.rowCount():
            self.dataChanged.emit(self.index(0, 0), self.index(self.rowCount() - 1, self.columnCount() - 1))

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._matches.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._headers)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self._headers[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        if role == Qt.ItemDataRole.DecorationRole and index.column() == 0:
            return self.parent().status_icon(self._cells(self.item(index.row()))[0])
        if role == Qt.ItemDataRole.ForegroundRole and index.column() == 1:
            return self.parent().palette().color(QPalette.ColorRole.Shadow)
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        text = self._cells(self.item(index.row()))[index.column()]
        return literal_tooltip(text) if role == Qt.ItemDataRole.ToolTipRole else text
