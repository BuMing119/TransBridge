# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Pair selection, manual overrides and per-file outcomes for one dialog."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt

from transbridge.application.projects.dictionary_batch import BatchPair, BatchResult
from transbridge.ui.foundation.components.review import literal_tooltip
from transbridge.ui.foundation.tabler_icons import tabler_icon

_HEADERS = ("原文插件", "译文文件", "格式", "状态", "已匹配 / 总词条", "新增", "更新", "未匹配")
_ISSUES = {
    "missing": "缺少原文",
    "ambiguous": "多个匹配",
    "conflict": "插件不一致",
    "unreadable": "无法读取",
    "unsupported": "格式不支持",
}
_STATUS = {
    "success": "已完成",
    "skipped": "已跳过",
    "failed": "失败",
    "cancelled": "已取消",
    "pending": "未执行",
}


@dataclass(frozen=True, slots=True)
class _Row:
    pair: BatchPair
    checked: bool
    manual: bool = False
    result: BatchResult | None = None

    @property
    def ready(self) -> bool:
        return bool(self.pair.plugin and not self.pair.blocked and self.pair.plugin != self.pair.translation)

    @property
    def status(self) -> str:
        if self.result:
            return _STATUS[self.result.status]
        if not self.ready:
            return _ISSUES.get(self.pair.issue, "无法读取" if self.pair.blocked else "缺少原文")
        return "手动配对" if self.manual else "已配对"

    def detail(self) -> str:
        pair, result = self.pair, self.result
        lines = []
        note = result.note if result else pair.note
        if note:
            lines.append(note)
        if result and result.status in ("success", "skipped"):
            lines.append(
                f"有效译文 {result.eligible} 条　无变化 {result.unchanged} 条　保留已有译文 {result.protected} 条　"
                f"重复词条 {result.duplicates} 条　未匹配 {result.total - result.matched} 条"
            )
        if pair.plugin:
            lines.append(f"原文插件  {pair.plugin}")
        lines.append(f"译文文件  {pair.translation}（{pair.format_label}）")
        return "\n".join(lines)

    def display(self, column: int) -> str:
        pair, result = self.pair, self.result
        if column < 4:
            return (
                pair.plugin.name if pair.plugin else pair.suggested_name or ("—" if pair.blocked else "选择插件"),
                pair.translation.name,
                pair.format_label,
                self.status,
            )[column]
        if not result or result.status not in ("success", "skipped"):
            return "—"
        return (
            f"{result.matched} / {result.total}",
            str(result.inserted),
            str(result.updated),
            str(result.total - result.matched),
        )[column - 4]


class PairModel(QAbstractTableModel):
    def __init__(self, parent):
        super().__init__(parent)
        self._rows: list[_Row] = []
        self._ready_icon = tabler_icon(parent, "circle-check", 16, semantic="success")
        self._warning_icon = tabler_icon(parent, "alert-triangle", 16)

    def rowCount(self, parent=QModelIndex()):  # noqa: N802 - Qt override
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()):  # noqa: N802 - Qt override
        return 0 if parent.isValid() else len(_HEADERS)

    def headerData(self, section, orientation, role):  # noqa: N802 - Qt override
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return _HEADERS[section]
        return None

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and index.column() == 0 and self._rows[index.row()].ready:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return row.display(index.column())
        if role == Qt.ItemDataRole.DecorationRole and index.column() == 3:
            if row.result and row.result.status in {"pending", "cancelled", "skipped"}:
                return None
            if not row.ready or (row.result and row.result.status == "failed"):
                return self._warning_icon
            return self._ready_icon
        if role == Qt.ItemDataRole.ToolTipRole:
            return literal_tooltip(row.detail())
        if role == Qt.ItemDataRole.AccessibleDescriptionRole and index.column() < 2:
            return "按回车选择原文插件" if index.column() == 0 else "按回车更换译文文件"
        if role == Qt.ItemDataRole.CheckStateRole and index.column() == 0 and row.ready:
            return Qt.CheckState.Checked if row.checked else Qt.CheckState.Unchecked
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):  # noqa: N802 - Qt override
        if role != Qt.ItemDataRole.CheckStateRole or not self.flags(index) & Qt.ItemFlag.ItemIsUserCheckable:
            return False
        self._rows[index.row()] = replace(
            self._rows[index.row()], checked=Qt.CheckState(value) == Qt.CheckState.Checked
        )
        self.dataChanged.emit(index, index, [role])
        return True

    def _reset(self, rows: list[_Row]) -> None:
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def pair_at(self, index: int) -> BatchPair:
        return self._rows[index].pair

    def detail(self, index: int) -> str:
        if 0 <= index < len(self._rows):
            row = self._rows[index]
            if row.result or not row.ready:
                return row.detail()
        return ""

    def has_results(self) -> bool:
        return any(row.result for row in self._rows)

    def translations(self) -> tuple[Path, ...]:
        return tuple(row.pair.translation for row in self._rows)

    def selected(self, *, failures_only: bool = False) -> tuple[BatchPair, ...]:
        return tuple(
            row.pair
            for row in self._rows
            if row.ready and row.checked and (not failures_only or (row.result and row.result.status == "failed"))
        )

    def summary(self) -> str:
        counts = Counter(row.status for row in self._rows)
        return "　".join(f"{status} {count} 项" for status, count in counts.items())

    def rescan(self, pairs: tuple[BatchPair, ...], plugins: tuple[Path, ...] = ()) -> None:
        previous = {row.pair.translation: row for row in self._rows}
        rows = []
        for pair in pairs:
            old = previous.get(pair.translation)
            manual = bool(old and old.manual and old.pair.plugin in plugins and not pair.blocked)
            if old and manual:
                pair = replace(pair, plugin=old.pair.plugin, note="已手动指定原文插件。", issue=None)
            if old and old.pair == pair:
                rows.append(old)
            else:
                rows.append(_Row(pair, checked=True, manual=manual))
        self._reset(rows)

    def change_pair(self, index: int, pair: BatchPair, *, manual: bool) -> None:
        self._rows[index] = _Row(pair, checked=True, manual=manual)
        self.dataChanged.emit(self.index(index, 0), self.index(index, len(_HEADERS) - 1))

    def remove(self, indices: set[int]) -> None:
        self._reset([row for i, row in enumerate(self._rows) if i not in indices])

    def record(self, results: tuple[BatchResult, ...]) -> None:
        by_path = {result.pair.translation: result for result in results}
        for i, row in enumerate(self._rows):
            if result := by_path.get(row.pair.translation):
                self._rows[i] = replace(row, result=result, checked=result.status not in ("success", "skipped"))
        self.dataChanged.emit(self.index(0, 0), self.index(len(self._rows) - 1, len(_HEADERS) - 1))
