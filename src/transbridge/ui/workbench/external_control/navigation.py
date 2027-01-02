# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Short, GUI-thread navigation commands for already authorized identities."""

from __future__ import annotations

from threading import Event
from typing import TYPE_CHECKING

from transbridge.application.io.identity import EntryKey
from transbridge.application.workbench_filters import updated_filter_state
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.workbench.row_selection import InvalidRowIdentity

if TYPE_CHECKING:
    from transbridge.ui.context import AppContext
    from transbridge.ui.workbench.step2 import Step2PreviewWidget

    from .state_reader import StateReader


def _search_fields(view):
    return view.search_all, view.search_key, view.search_original, view.search_translation


class FilterRequest:
    """Observe this particular query. No delayed callback is allowed to change the view."""

    def __init__(self, step2: Step2PreviewWidget, reader: StateReader):
        self._reader = reader
        self._binding = reader.binding()
        self._revision = reader.revision()
        self._intent = reader.intent_revision()
        self._installed = Event()
        # A stale query can drop its callback. Keep only the event in the
        # paging queue, never a delayed command or a reference to this window.
        if step2.when_filtered_entries_ready(self._installed.set):
            self._installed.set()

    def ready(self) -> bool:
        if self._reader.binding() != self._binding:
            raise WorkbenchError("BINDING_EXPIRED", "原目标已失效，工程、版本或来源已切换。")
        if self._reader.intent_revision() != self._intent:
            raise WorkbenchError("VIEW_CHANGED", "工作台视图已改变。")
        if self._reader.revision() != self._revision:
            raise WorkbenchError("READ_STALE", "筛选期间工作台内容已变化。")
        return self._installed.is_set() and self._reader.ready()


class Navigation:
    def __init__(self, ctx: AppContext, step2: Step2PreviewWidget, state_reader: StateReader):
        self._ctx = ctx
        self._step2 = step2
        self._surface = step2.workbench_surface
        self._reader = state_reader

    def check_idle(self) -> None:
        if self._reader.editing():
            raise WorkbenchError("ENTRY_EDITING", "工作台有正在编辑或待恢复的草稿。")
        if self._surface.filters_view.search_timer.isActive():
            raise WorkbenchError("VIEW_CHANGED", "用户正在修改筛选。")
        if not self._reader.ready():
            raise WorkbenchError("QUERY_PENDING", "工作台筛选尚未完成。", retryable=True)

    def _rows(self, keys: tuple[EntryKey, ...]) -> tuple[int, ...]:
        self.check_idle()
        try:
            return self._surface.row_selection.rows_for_keys(keys)
        except InvalidRowIdentity as exc:
            raise WorkbenchError("ENTRY_CONFLICT", "词条身份不完整或有歧义。") from exc
        except LookupError as exc:
            raise WorkbenchError("ENTRY_OUTSIDE_FILTER", "词条不在当前筛选结果中。") from exc
        except ValueError as exc:
            raise WorkbenchError("VIEW_CHANGED", "无法在当前工作台核对完整的词条身份。") from exc

    def select(self, keys: tuple[EntryKey, ...], *, mode: str = "replace") -> None:
        if mode not in {"replace", "add", "remove"}:
            raise WorkbenchError("INVALID_PARAMS", "选区操作必须是 replace、add 或 remove。")
        rows = self._rows(keys)
        self._surface.table.select_rows(rows, select=mode != "remove", replace=mode == "replace")

    def focus(self, key: EntryKey, *, select: bool = False) -> None:
        (row,) = self._rows((key,))
        self._surface.table.focus_row(row, select=select)
        if self._reader.focus() != key:
            raise WorkbenchError("VIEW_CHANGED", "工作台未能定位目标词条。")

    def filter(self, **options) -> FilterRequest:
        self.check_idle()
        if "search_query" in options:
            length = len(options["search_query"].encode("utf-16-le")) // 2
            if any(length > field.maxLength() for field in _search_fields(self._surface.filters_view)):
                raise WorkbenchError("INVALID_PARAMS", "搜索内容超过输入框长度限制。")
        try:
            state = updated_filter_state(self._ctx.filter_state, options, self._ctx.label_library)
        except ValueError as exc:
            raise WorkbenchError("INVALID_PARAMS", "筛选字段、阶段、分类或标签无效或不唯一。") from exc
        self._ctx.filter_state = state
        return FilterRequest(self._step2, self._reader)
