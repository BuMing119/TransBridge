# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compute a candidate range off-thread. Only an explicit Qt poll may install it."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from threading import Event

from transbridge.application.io.identity import EntryKey
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.workbench.filters_presenter import FilterState
from transbridge.ui.workbench.resident_rows import RangeResult, ResultScope, query_resident_rows
from transbridge.ui.workers import ApiWorker


@dataclass(frozen=True, slots=True)
class ViewBookmark:
    filters: FilterState
    sort: tuple[int | None, bool]
    selection: Sequence[EntryKey]
    focus: EntryKey | None
    top: EntryKey | None
    vertical: int
    horizontal: int


@dataclass(frozen=True, slots=True)
class PreparedView:
    result: RangeResult
    rows: tuple[int, ...] = ()
    missing: int = 0


def _prepare(source: RangeResult, bookmark: ViewBookmark, scope: ResultScope | None, cancel: Event):
    if scope is not None:
        rows = source.rows
        if any(key not in rows.key_positions for key in scope.keys):
            return WorkbenchError("ENTRY_CONFLICT", "部分结果已不在当前来源，请重新读取。")
        if not rows.ambiguous_keys.isdisjoint(scope.keys):
            return WorkbenchError("ENTRY_CONFLICT", "词条身份有歧义，请核对来源。")
        result = query_resident_rows(source, FilterState(), bookmark.sort, cancel, scope=scope)
        return PreparedView(result) if result is not None else None
    if bookmark.filters == FilterState() and bookmark.sort == (None, False):
        result = source
    else:
        result = query_resident_rows(source, bookmark.filters, bookmark.sort, cancel)
    if result is None or cancel.is_set():
        return None
    positions = result.rows.key_positions
    selected = tuple(positions[key] for key in bookmark.selection if key in positions)
    missing = {key for key in bookmark.selection if key not in positions}
    missing.update(key for key in (bookmark.focus, bookmark.top) if key is not None and key not in positions)
    return PreparedView(result, selected, len(missing))


class ResultRequest:
    def __init__(
        self,
        source: RangeResult,
        bookmark: ViewBookmark,
        scope: ResultScope | None,
        *,
        check: Callable[[], None],
        publish: Callable[[PreparedView], None],
    ):
        self._check = check
        self._publish = publish
        self._cancel = Event()
        self._completed = False
        self._results = []
        worker = ApiWorker(
            _prepare,
            source,
            bookmark,
            scope,
            self._cancel,
            route_http_errors=False,
            report_api_status=False,
            cancel_read_on_close=self._cancel.set,
        )
        worker.result.connect(self._results.append)
        worker.error.connect(self._failed)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _failed(self, _error):
        self._results.append(WorkbenchError("QUERY_FAILED", "准备结果失败，请重新读取后再试。"))

    def cancel(self):
        self._cancel.set()

    def ready(self) -> bool:
        if self._completed:
            return True
        if self._cancel.is_set():
            raise WorkbenchError("VIEW_CHANGED", "当前视图已更改，未替换工作台结果。")
        self._check()
        if not self._results:
            return False
        prepared = self._results[0]
        if isinstance(prepared, WorkbenchError):
            raise prepared
        if prepared is None:
            raise WorkbenchError("VIEW_CHANGED", "当前视图已更改，未替换工作台结果。")
        self._publish(prepared)
        self._completed = True
        return True
