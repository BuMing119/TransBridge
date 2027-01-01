# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Install a temporary result scope without leaving the project's real table."""

from __future__ import annotations

from dataclasses import replace
from time import monotonic

from PyQt6.QtCore import QItemSelection, QItemSelectionModel, QObject, QTimer

from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.workbench.filters_presenter import FilterState
from transbridge.ui.workbench.resident_rows import ResultScope

from .result_bar import ResultBar
from .result_request import PreparedView, ResultRequest, ViewBookmark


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
        self._owner = None
        self._content = None
        self._title = ""
        self._pending: ResultRequest | None = None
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

    def before_navigation(self):
        """A later, otherwise valid navigation cannot recover lost restore rights."""
        if self._owner is not None and self._owner != self._token():
            self._owner = None

    def adopt(self):
        """Track the view revision produced by a successful script navigation."""
        if self._owner is not None:
            self._owner = self._token()

    def disown(self):
        """Release script ownership without discarding the user's exit option."""
        self._owner = None
        if self._pending is not None and not self._timer.isActive():
            self._pending.cancel()
            self._pending = None

    def _check_ready(self):
        if self._paging.collection is None:
            raise WorkbenchError("UNAVAILABLE", "当前来源不支持临时结果，请在本地工程工作台中打开来源。")
        self._nav.check_idle()
        if self._timer.isActive():
            raise WorkbenchError("VIEW_CHANGED", "用户正在退出结果，请等待完成。")
        if not self._paging.query_ready or self._filters.search_timer.isActive():
            raise WorkbenchError("QUERY_PENDING", "请等待当前筛选完成。", retryable=True)

    def show(self, keys, *, title: str) -> ResultRequest:
        self._check_ready()
        if self._bookmark is not None and self._owner != self._token():
            raise WorkbenchError("VIEW_CHANGED", "用户已接手，请先在工作台退出当前结果。")
        bookmark = self._bookmark or self._snapshot()
        scope = ResultScope(frozenset(keys), bookmark.filters, bookmark.sort)
        return self._start(bookmark, scope, title)

    def restore(self) -> ResultRequest:
        self._check_ready()
        if self._bookmark is None or self._owner != self._token():
            raise WorkbenchError("VIEW_CHANGED", "当前结果已退出或用户已接手。")
        return self._start(self._bookmark, None, "")

    def _start(self, bookmark, scope, title):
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
                raise WorkbenchError("READ_STALE", "来源已更改，请重新读取。")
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
                self._owner = self._token()

        self._pending = ResultRequest(source, destination, scope, check=check, publish=publish)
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
        self._owner = None
        self._deadline = monotonic() + 10
        self.bar.button.setEnabled(False)
        self._timer.start()

    def _poll_exit(self):
        try:
            if monotonic() >= self._deadline:
                self._pending.cancel()
                raise WorkbenchError("TIMEOUT", "恢复超时，请重试。")
            if not self._pending.ready():
                return
        except WorkbenchError as error:
            self.bar.set_message(error.message)
        self._timer.stop()
        self.bar.button.setEnabled(True)
