# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Install a temporary result scope without leaving the project's real table."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from threading import Event
from time import monotonic

from PyQt6.QtCore import QItemSelection, QItemSelectionModel, QObject, QTimer

from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.workbench.filters_presenter import FilterState
from transbridge.ui.workbench.resident_rows import ResultScope

from .result_bar import ResultBar
from .result_request import PreparedView, ResultRequest, ViewBookmark


@dataclass(frozen=True, slots=True)
class _PendingResult:
    owner: str | None
    request: ResultRequest
    cancelled: Event = field(default_factory=Event)

    def cancel(self):
        # A script may stop polling on its worker before the next Qt dispatch.
        self.request.cancel()
        self.cancelled.set()

    def ready(self):
        try:
            return self.request.ready()
        except WorkbenchError:
            self.cancel()
            raise


class ResultView(QObject):
    """Window-owned. A transport disconnect never removes an installed result."""

    def __init__(self, ctx, step2, state_reader, navigation):
        super().__init__(step2)
        surface = step2.workbench_surface
        self._table = surface.table
        self._filters = surface.filters_view
        self._paging = surface.paging
        self._state = state_reader
        self._nav = navigation
        self._bookmark: ViewBookmark | None = None
        self._ownership: tuple[str | None, tuple] | None = None
        self._content = None
        self._title = ""
        self._pending: _PendingResult | None = None
        self.bar = ResultBar(step2)
        layout = step2.layout()
        layout.insertWidget(layout.indexOf(self._filters) + 1, self.bar)
        self.bar.exit_requested.connect(self._exit)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._poll_exit)
        self._deadline = 0.0
        self._paging.restoring_filters.connect(self._filters.apply_state)
        self._paging.page_ready.connect(self._update_bar)
        ctx.collection_changed.connect(self._update_bar)

    def _update_bar(self, *_):
        scope = self._paging.result_scope
        if scope is None:
            if self._bookmark is not None:
                self._timer.stop()
                self.disown()
                self._bookmark = None
                self.bar.button.setEnabled(True)
                self.bar.hide()
            return
        self.bar.update_result(
            self._title,
            total=len(scope.keys),
            visible=self._table.rowCount(),
            stale=self._content != self._paging.collection.collection_revision,
        )

    def _snapshot(self) -> ViewBookmark:
        table = self._table
        top = table.entry_at_row(table.viewport_rows()[0])
        return ViewBookmark(
            self._filters.state(),
            self._paging.sort,
            self._state.freeze_selection(),
            self._state.focus(),
            top.identity if top is not None else None,
            table.verticalScrollBar().value(),
            table.horizontalScrollBar().value(),
        )

    def _token(self):
        return (
            self._state.view_revision(),
            self._filters.state(),
            self._paging.sort,
            self._paging.result_scope,
            self._table.verticalScrollBar().value(),
            self._table.horizontalScrollBar().value(),
        )

    def before_navigation(self, *, owner: str | None = None):
        """A later, otherwise valid navigation cannot recover lost restore rights."""
        pending = self._pending
        if pending is not None and pending.owner != owner and not pending.cancelled.is_set():
            raise WorkbenchError("BUSY", "工作台正在切换临时结果。", retryable=True)
        if self._ownership is not None:
            current, token = self._ownership
            if current != owner:
                raise WorkbenchError("VIEW_CHANGED", "当前结果属于其他会话。")
            if token != self._token():
                self._ownership = None

    def adopt(self, *, owner: str | None = None):
        """Track the view revision produced by a successful script navigation."""
        if self._ownership is not None and self._ownership[0] == owner:
            self._ownership = owner, self._token()

    def disown(self, *, owner: str | None = None):
        """Release script ownership without discarding the user's exit option."""
        if owner is None or (self._ownership is not None and self._ownership[0] == owner):
            self._ownership = None
        if self._pending is not None and not self._timer.isActive() and owner in (None, self._pending.owner):
            self._pending.cancel()
            self._pending = None

    def _check_ready(self):
        if self._paging.collection is None:
            raise WorkbenchError("UNAVAILABLE", "当前来源不支持临时结果。")
        self._nav.check_idle()
        if self._timer.isActive():
            raise WorkbenchError("VIEW_CHANGED", "用户正在退出结果。")
        if not self._paging.query_ready or self._filters.search_timer.isActive():
            raise WorkbenchError("QUERY_PENDING", "当前筛选尚未完成。", retryable=True)

    def show(self, keys, *, title: str, owner: str | None = None) -> _PendingResult:
        self._check_ready()
        self.before_navigation(owner=owner)
        if self._bookmark is not None and self._ownership is None:
            raise WorkbenchError("VIEW_CHANGED", "用户已接手当前结果。")
        bookmark = self._bookmark or self._snapshot()
        scope = ResultScope(frozenset(keys), bookmark.filters, bookmark.sort)
        return self._start(bookmark, scope, title, owner=owner)

    def restore(self, *, owner: str | None = None) -> _PendingResult:
        self._check_ready()
        self.before_navigation(owner=owner)
        if self._bookmark is None or self._ownership is None:
            raise WorkbenchError("VIEW_CHANGED", "当前结果已退出或用户已接手。")
        return self._start(self._bookmark, None, "", owner=owner)

    def _start(self, bookmark, scope, title, *, owner=None):
        if self._pending is not None:
            self._pending.cancel()
        token = self._token()
        revision = self._state.revision()
        binding = self._state.binding()
        source = self._paging.resident
        destination = bookmark if scope is None else replace(bookmark, sort=self._paging.sort)

        def check():
            if self._paging.closed or self._state.binding() != binding:
                raise WorkbenchError("BINDING_EXPIRED", "工程、版本或来源已切换。")
            if self._state.revision() != revision or self._paging.resident is not source:
                raise WorkbenchError("READ_STALE", "来源已更改。")
            if not self._paging.query_ready or token != self._token():
                raise WorkbenchError("VIEW_CHANGED", "用户已调整视图，未替换工作台结果。")
            self._nav.check_idle()

        def publish(prepared: PreparedView):
            self._pending = None
            self._title = title
            self._bookmark = bookmark
            self._content = self._paging.collection.collection_revision
            self._filters.apply_state(FilterState() if scope is not None else bookmark.filters)
            self._table.restore_sort(*destination.sort)
            self._paging.install_prepared_query(prepared.result, scope=scope, sort=destination.sort)
            if scope is None:
                self._restore_selection(bookmark, prepared)
            else:
                self._select_results()
                self._ownership = owner, self._token()

        request = ResultRequest(source, destination, scope, check=check, publish=publish)
        self._pending = _PendingResult(owner, request)
        return self._pending

    def _select_results(self):
        table = self._table
        if table.rowCount():
            # QTableView.selectAll also sets the legacy marked translation scope.
            selection = QItemSelection(table.model().index(0, 0), table.model().index(table.rowCount() - 1, 0))
            flags = QItemSelectionModel.SelectionFlag
            table.selectionModel().select(selection, flags.ClearAndSelect | flags.Rows)
            table.focus_row(0)

    def _restore_selection(self, bookmark, prepared):
        table = self._table
        table.select_rows(prepared.rows, replace=True)
        table.restore_current_entry(bookmark.focus)
        position = prepared.result.rows.key_positions.get(bookmark.top, bookmark.vertical)
        table.verticalScrollBar().setValue(position)
        table.horizontalScrollBar().setValue(bookmark.horizontal)
        if prepared.missing:
            self.bar.show_notice(f"已恢复原视图，有 {prepared.missing} 条原选区或定位目标已不可见。")

    def _exit(self):
        if self._bookmark is None:
            self.bar.hide()
            return
        try:
            self._check_ready()
            self._start(self._bookmark, None, "")
        except WorkbenchError as error:
            self.bar.set_message(error.message)
            return
        self._ownership = None
        self._deadline = monotonic() + 10
        self.bar.button.setEnabled(False)
        self._timer.start()

    def _poll_exit(self):
        try:
            if monotonic() >= self._deadline:
                self._pending.cancel()
                raise WorkbenchError("TIMEOUT", "恢复原视图超时。")
            if not self._pending.ready():
                return
        except WorkbenchError as error:
            self.bar.set_message(error.message)
        self._timer.stop()
        self.bar.button.setEnabled(True)
