# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Address the workbench's Qt row selection through stable entry identities."""

from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtWidgets import QAbstractItemView

from transbridge.application.io.identity import EntryKey
from transbridge.ui.project_labels import entry_label_key

from .translation_table_columns import COL_KEY


@dataclass(frozen=True, slots=True)
class SelectionBookmark:
    """Keep row identities, not transient Qt indexes, across a table reset."""

    selected: tuple[EntryKey, ...] = ()
    current: EntryKey | None = None
    top: EntryKey | None = None
    scroll: int = 0

    @classmethod
    def capture(cls, table):
        selected = tuple(
            entry.identity
            for index in table.selectionModel().selectedRows(COL_KEY)
            if (entry := table.entry_at_row(index.row())) is not None
        )
        current = table.entry_at_row(table.currentIndex().row())
        scroll = table.verticalScrollBar().value()
        top_row = table.rowAt(0)
        if top_row < 0 and table.rowCount():
            top_row = min(scroll, table.rowCount() - 1)
        top = table.entry_at_row(top_row)
        return cls(
            selected, None if current is None else current.identity, None if top is None else top.identity, scroll
        )

    def restore(self, table, *, preserve_scroll):
        table.select_rows(row for key in self.selected if (row := table.row_for_identity(key)) >= 0)
        table.restore_current_entry(self.current)
        if not preserve_scroll:
            return
        row = table.row_for_identity(self.top)
        if row >= 0:
            table.scrollTo(table.model().index(row, COL_KEY), QAbstractItemView.ScrollHint.PositionAtTop)
        elif self.scroll:
            table.verticalScrollBar().setValue(min(self.scroll, table.verticalScrollBar().maximum()))


def logical_selection(known, rows, spans):
    """Retain known identities of selected rows as pages enter and leave the viewport."""
    known = known | {row: entry_label_key(entry) for row, entry in rows.items()}
    return {row: key for row, key in known.items() if any(start <= row <= end for start, end in spans)}


class InvalidRowIdentity(ValueError):
    """A complete, unique identity is required for a position-sensitive operation."""


class WorkbenchRowSelection:
    def __init__(self, context, table, paging, *, is_current):
        self._context = context
        self._table = table
        self._paging = paging
        self._is_current = is_current
        context.workbench_row_selection = self

    def close(self):
        if self._context.workbench_row_selection is self:
            self._context.workbench_row_selection = None

    def entries(self):
        paging, table = self._paging, self._table
        if paging.query_ready:
            return tuple(
                entry for first, last in table.selected_row_spans() for entry in paging.result.entries[first : last + 1]
            )
        return tuple(
            entry
            for first, last in table.selected_row_spans()
            for row in range(first, last + 1)
            if (entry := table.entry_at_row(row)) is not None
        )

    def is_complete(self):
        paging = self._paging
        return paging.collection is None or paging.query_ready or not self._table.selected_row_spans()

    def _active_collection(self):
        collection = self._context.collection
        if collection is None or not self._is_current(collection):
            raise ValueError("活动来源已变化，请等待工作台载入后重新选择。")
        return collection

    def rows_for_keys(self, keys: tuple[EntryKey, ...]) -> tuple[int, ...]:
        """Resolve the entire operation before changing selection, without legacy ID fallbacks."""
        collection = self._active_collection()
        paging, table = self._paging, self._table
        if paging.collection is not None and (paging.collection is not collection or not paging.query_ready):
            raise ValueError("请等待当前来源的筛选范围准备完成。")
        ambiguous = paging.resident.rows.ambiguous_keys if paging.resident is not None else frozenset()
        rows = []
        for key in keys:
            if not isinstance(key, EntryKey) or (ambiguous and key in ambiguous):
                raise InvalidRowIdentity("请使用完整且唯一的词条身份。")
            row = table.row_for_identity(key)
            entry = table.entry_at_row(row) if row >= 0 else None
            if entry is None or entry.identity != key:
                raise LookupError("词条不在当前工作台筛选结果中。")
            rows.append(row)
        return tuple(rows)

    def apply(self, entry_ids, action):
        table = self._table
        collection = self._active_collection()
        if action == "clear":
            table.clearSelection()
            return
        if action not in {"select", "deselect"}:
            raise ValueError("请选择选中、取消选中或清空表格选区。")
        paging = self._paging
        if paging.collection is not None:
            # Require the projected filter and sort, even for a loaded first page.
            paging.filtered_entries()
        rows = []
        for key in entry_ids:
            if not isinstance(key, str) or not key:
                raise ValueError("词条标识必须是非空字符串。")
            if paging.collection is not None:
                alias_row = table.find_entry_row(-1, key)
                try:
                    identity = EntryKey.deserialize(key)
                except ValueError:
                    if paging.ambiguous_row_id(key):
                        raise ValueError("词条标识有歧义，请使用完整词条身份。") from None
                    identity = EntryKey(paging.collection.source.info.namespace, key)
                row = table.row_for_identity(identity)
                if row < 0:
                    row = alias_row
                if alias_row >= 0 and alias_row != row:
                    raise ValueError("词条标识有歧义，请使用完整词条身份。")
            else:
                entry = collection.get(key, reject_ambiguous=True)
                row = -1 if entry is None else table.row_for_identity(entry.identity)
            if row >= 0:
                entry = table.entry_at_row(row)
                if entry.requires_original_match and key != entry.identity.serialize():
                    raise ValueError("请使用查询结果中包含原文的完整词条身份。")
            if row < 0:
                raise ValueError("词条不在当前工作台筛选结果中或标识有歧义，请使用查询结果中的完整 key。")
            rows.append(row)
        table.select_rows(rows, select=action == "select")
