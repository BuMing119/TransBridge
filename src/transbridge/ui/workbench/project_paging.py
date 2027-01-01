# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Display a quick first page and retain the complete active Workbench source."""

from __future__ import annotations

from collections.abc import Callable
from threading import Event
from typing import TYPE_CHECKING

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from transbridge.application.dialogue.index import CONTEXT_RECORD_TYPES, record_type
from transbridge.application.io.contracts import FormatId
from transbridge.application.workbench_labels import LabelAliases
from transbridge.persistence.project_store.paged_reads import WORKBENCH_PAGE_SIZE
from transbridge.ui.project_rows import ProjectRowsCollection
from transbridge.ui.workbench.filters_presenter import FilterState
from transbridge.ui.workbench.resident_rows import (
    ResidentTableRows,
    ResultScope,
    load_resident_rows,
    patch_resident_rows,
    query_resident_rows,
)
from transbridge.ui.workers import ApiWorker

if TYPE_CHECKING:
    from transbridge.ui.workbench.translation_table import TranslationTable

_DEFAULT_QUERY = FilterState(), (None, False), None


class WorkbenchProjectPaging(QObject):
    page_ready = pyqtSignal(object, object, object, int)
    statistics_ready = pyqtSignal(object, object)
    entry_edit_requested = pyqtSignal(object)
    scope_selection_changed = pyqtSignal()
    restoring_filters = pyqtSignal(object)
    terminology_window_changed = pyqtSignal(object)
    error_changed = pyqtSignal(str)

    def __init__(
        self,
        parent: QObject,
        *,
        table: TranslationTable,
        filter_state: Callable[[], FilterState],
        terminology_active: Callable[[], bool],
    ) -> None:
        super().__init__(parent)
        self._table = table
        self._filter_state = filter_state
        self._terminology_active = terminology_active
        self.collection = None
        self.worker = None
        self.sort = (None, False)
        self.result_scope: ResultScope | None = None
        self.result = None
        self._result_key = None
        self.resident = None
        self._resident_worker = None
        self._resident_revision = None
        self._resident_cancel = Event()
        self._query_cancel = Event()
        self._requested_query = None
        self._terminology_window = None
        self._error_key = None
        self.statistics = None
        self._statistics_key = None
        self._statistics_worker = None
        self._callbacks = []
        self._closed = Event()
        self._rendering = False
        self._selected_query = None
        self._viewport_timer = QTimer(self)
        self._viewport_timer.setSingleShot(True)
        self._viewport_timer.timeout.connect(self._load_viewport)
        bar = table.verticalScrollBar()
        bar.valueChanged.connect(self._queue_viewport)
        bar.rangeChanged.connect(self._queue_viewport)
        table.scope_sort_requested.connect(self._sort_requested)
        table.scope_select_all_requested.connect(self._select_all)
        table.selectionModel().selectionChanged.connect(self._selection_changed)
        parent.destroyed.connect(self.close)

    def source_changed(self):
        self._queue_resident()
        self._queue_statistics()

    def refresh(self, collection) -> bool:
        collection = collection if isinstance(collection, ProjectRowsCollection) else None
        if self.collection is not collection:
            self._resident_cancel.set()
            self._resident_cancel = Event()
            self._query_cancel.set()
            if self.result_scope is not None:
                self.sort = self.result_scope.original_sort
                self._table.restore_sort(*self.sort)
                self.restoring_filters.emit(self.result_scope.original_filter)
            self.collection = collection
            self.resident = self._resident_revision = self.result_scope = None
            self.result = self._result_key = None
            self._requested_query = self._selected_query = self._terminology_window = None
            self.statistics = self._statistics_key = None
            self._callbacks.clear()
            if collection is not None:
                self._display()
        if self._error_key is not None and self._error_key != self._read_key():
            self._clear_error()
        if collection is None:
            return False
        revision = collection.collection_revision
        if self.resident is not None and revision != self._resident_revision:
            self.resident = patch_resident_rows(self.resident, collection.view_updates_from(self._resident_revision))
            self._resident_revision = revision
            if self.resident is None and self.result_scope is None:
                self.result = self._result_key = None
        self.request_query()
        self._queue_statistics()
        return True

    def request_query(self) -> None:
        if self.collection is None or self._closed.is_set():
            return
        key = self._query_key()
        if key != self._requested_query:
            self._query_cancel.set()
            self._query_cancel = Event()
            self._requested_query = key
        if not self.resident_ready:
            if key[2:] == _DEFAULT_QUERY:
                self._display()
            self._queue_resident()
            return
        if key == self._result_key:
            self._display()
            return
        if key[2:] == _DEFAULT_QUERY:
            self._install_query(key, self.resident)
            return
        if self.worker is None:
            source, cancelled = self.resident, self._query_cancel
            self._run(
                lambda: query_resident_rows(source, key[2], key[3], cancelled, scope=key[4]),
                lambda result: self._install_query(key, result),
                query_key=key,
            )

    @property
    def resident_ready(self):
        return (
            self.collection is not None
            and self.resident is not None
            and self._resident_revision == self.collection.collection_revision
        )

    def _queue_resident(self):
        if self.collection is not None and not self.resident_ready and not self._closed.is_set():
            QTimer.singleShot(0, self._load_resident)

    def _load_resident(self, *, retry=True):
        collection = self.collection
        if collection is None or self.resident_ready or self._closed.is_set() or self._resident_worker is not None:
            return
        key, cancelled = self._read_key(), self._resident_cancel
        rows = collection.query_rows()
        results, errors = [], []
        worker = ApiWorker(lambda: load_resident_rows(rows, cancelled), route_http_errors=False)
        self._resident_worker = worker

        def finished():
            self._resident_worker = None
            worker.deleteLater()
            if self._closed.is_set():
                return
            if cancelled.is_set() or key != self._read_key():
                self._queue_resident()
            elif results and results[0] is not None:
                self.resident, self._resident_revision = results[0], key[1]
                self._clear_error()
                self.request_query()
            elif errors and retry:
                self._load_resident(retry=False)
            elif errors:
                self._error("无法加载全部词条，请重新打开工程。")

        worker.result.connect(results.append)
        worker.error.connect(errors.append)
        worker.finished.connect(finished)
        worker.start()

    def when_ready(self, callback) -> bool:
        if self.collection is None or self.query_ready:
            return True
        self._callbacks.append((self._query_key(), callback))
        self.request_query()
        return False

    @property
    def query_ready(self):
        return self.collection is not None and self._result_key == self._query_key()

    def ambiguous_row_id(self, entry_id):
        return self.resident is not None and entry_id in self.resident.rows.ambiguous_ids

    def filtered_entries(self):
        return self._completed_query().entries

    def marked_entries(self):
        return self._completed_query().marked

    def selected_entry_ids(self):
        if self.collection is not None and self._selected_query == self._query_key() == self._result_key:
            return self.result.identities
        return None

    def selected_row_entry_ids(self):
        table = self._table
        if self.query_ready:
            identities = self.result.identities
            return tuple(key for start, end in table.selected_row_spans() for key in identities[start : end + 1])
        return table.selected_entry_ids()

    def selection_needs_query(self):
        if self.collection is None or self._result_key == self._query_key():
            return False
        table = self._table
        return sum(end - start + 1 for start, end in table.selected_row_spans()) > len(table.selected_entry_ids())

    def selection_entries(self, displayed):
        if self.collection is not None and self._result_key == self._query_key():
            return self.result.entries
        return displayed

    def selection_labels(self, displayed):
        if self.collection is not None and self._result_key == self._query_key():
            return self.result.labels
        return displayed

    def label_target_error(self, targets, displayed_entries):
        if self.collection is not None:
            if self.resident is None:
                return "请等待完整的工程标签范围准备完成。"
            rows = self.resident.rows
            if len(rows.positions) == len(rows.entries):
                return ""
            entries = rows.entries
        else:
            entries = displayed_entries
        from transbridge.application.workbench_filters import entry_label_key

        aliases = LabelAliases()
        for entry in entries:
            key = entry_label_key(entry)
            if key in targets:
                aliases.observe(entry, key)
        try:
            aliases.require_unique(targets)
        except ValueError as exc:
            return str(exc)
        return ""

    def open_entry(self, key):
        if self._closed.is_set():
            return
        collection = self.collection
        entry = None if collection is None else collection.get(key)
        task_entry = (
            entry is not None
            and collection.source.info.format_id is FormatId.PLUGIN_SSE
            and record_type(entry) in CONTEXT_RECORD_TYPES
        )
        # A task row can navigate its cached relationships immediately. Ordinary
        # rows still need the complete opening filter for previous/next editing.
        if task_entry or self.when_ready(lambda: self.open_entry(key)):
            self.entry_edit_requested.emit(key)

    def locate(self, target, *, select=False):
        if not self.when_ready(lambda: self.locate(target, select=select)):
            return
        if self.result is None:
            return
        positions = self.result.rows.positions if isinstance(target, str) else self.result.rows.key_positions
        row = positions.get(target)
        if row is not None:
            self._table.focus_row(row, select=select)

    def _select_all(self):
        if self.collection is None or not self.when_ready(self._select_all):
            return
        self._selected_query = self._query_key()
        self.scope_selection_changed.emit()

    def _selection_changed(self, *_):
        if not self._rendering:
            self._selected_query = None
            if self.selection_needs_query():
                self.request_query()

    def _completed_query(self):
        if self._result_key != self._query_key():
            raise RuntimeError("请等待完整的工程筛选范围准备完成。")
        return self.result

    def _query_key(self):
        return (
            self.collection,
            self.collection.collection_revision,
            self._filter_state(),
            self.sort,
            self.result_scope,
        )

    def _read_key(self):
        collection = self.collection
        return None if collection is None else (collection, collection.collection_revision, collection.token)

    def _sort_requested(self, column, descending):
        self.sort = column, descending
        if self.collection is not None:
            self.request_query()

    def _queue_viewport(self, *_args):
        if (
            self.collection is not None
            and not self._closed.is_set()
            and (not self.resident_ready or self._terminology_active())
        ):
            self._viewport_timer.start(0)

    def _load_viewport(self):
        if self.worker is not None or self.collection is None or self._closed.is_set():
            return
        collection = self.collection
        first, last = self._table.viewport_rows()
        if last < first:
            return
        start = first // WORKBENCH_PAGE_SIZE * WORKBENCH_PAGE_SIZE
        requested = tuple(range(start, last + 1, WORKBENCH_PAGE_SIZE))
        if self.resident_ready:
            if requested != self._terminology_window and self._terminology_active():
                self._terminology_window = requested
                visible = (self.result or self.resident).entries
                stop = requested[-1] + WORKBENCH_PAGE_SIZE
                self.terminology_window_changed.emit(visible[start:stop])
            return
        offsets = collection.missing_pages(requested)
        if not offsets:
            return
        page_key = self._read_key()
        token = collection.token

        def accept(rows):
            if (
                collection is self.collection
                and not self.resident_ready
                and collection.install_pages(rows, token, requested)
            ):
                self._display()

        self._run(
            lambda: tuple((offset, collection.read_page(offset, token)) for offset in offsets),
            accept,
            page_key=page_key,
        )

    def install_prepared_query(self, result, *, scope: ResultScope | None, sort):
        """Publish an already computed result after the view owner revalidates the query."""
        self._query_cancel.set()
        self._query_cancel = Event()
        self.result_scope, self.sort = scope, sort
        self._requested_query = self._query_key()
        self._install_query(self._requested_query, result)

    def _install_query(self, key, result):
        if self.collection is None or key != self._query_key() or self._closed.is_set():
            return
        self.result, self._result_key = result, key
        self._display()
        callbacks, self._callbacks = self._callbacks, []
        for requested, callback in callbacks:
            if requested == key:
                callback()

    def table_range(self):
        if self.result is not None:
            scope = (self.collection,) if self._result_key[2:] == _DEFAULT_QUERY else self._result_key
            return len(self.result.entries), self.result.rows, scope
        if self.resident_ready:
            return len(self.resident.entries), self.resident.rows, (self.collection,)
        return len(self.collection), self.collection.logical_rows(), (self.collection,)

    def _display(self):
        if self.collection is None:
            return
        total, rows, _scope = self.table_range()
        if not isinstance(rows, ResidentTableRows):
            labels = self.collection.labels()
            entries = tuple(rows.values())
        else:
            labels = (self.result or self.resident).labels
            first, last = self._table.viewport_rows()
            if self._table.render_session.content_scope != _scope:
                first, last = 0, WORKBENCH_PAGE_SIZE - 1
            start = first // WORKBENCH_PAGE_SIZE * WORKBENCH_PAGE_SIZE
            self._terminology_window = tuple(range(start, last + 1, WORKBENCH_PAGE_SIZE))
            stop = (max(first, last) // WORKBENCH_PAGE_SIZE + 1) * WORKBENCH_PAGE_SIZE
            entries = rows.entries[start:stop]
        self._rendering = True
        try:
            self.page_ready.emit(self.collection, entries, labels, total)
        finally:
            self._rendering = False
        self._queue_viewport()

    def _request_statistics(self, *, retry=True):
        collection = self.collection
        if collection is None or self._closed.is_set() or self._statistics_worker is not None:
            return
        key = self._read_key()
        if key == self._statistics_key:
            return
        worker = ApiWorker(collection.workbench_statistics, route_http_errors=False)
        self._statistics_worker = worker
        errors = []

        def received(value):
            if self._read_key() == key and not self._closed.is_set():
                self.statistics = value
                self._statistics_key = key
                self.statistics_ready.emit(collection, value)

        def finished():
            self._statistics_worker = None
            worker.deleteLater()
            if self._closed.is_set():
                return
            if self._read_key() != key:
                QTimer.singleShot(0, self._request_statistics)
            elif errors and retry:
                self._request_statistics(retry=False)
            elif errors:
                self._error("无法读取当前来源的翻译统计。")

        worker.result.connect(received)
        worker.error.connect(errors.append)
        worker.finished.connect(finished)
        worker.start()

    def _queue_statistics(self):
        if self.collection is not None and not self._closed.is_set():
            QTimer.singleShot(0, self._request_statistics)

    def current_stage_counts(self, collection):
        if (collection, collection.collection_revision, collection.token) == self._statistics_key:
            return self.statistics.stages
        return None

    @property
    def closed(self) -> bool:
        return self._closed.is_set()

    def close(self):
        if self._closed.is_set():
            return
        self._closed.set()
        self._viewport_timer.stop()
        self._resident_cancel.set()
        self._query_cancel.set()
        self.collection = None
        self.resident = self.result = self.result_scope = None
        self._callbacks.clear()

    def _run(self, operation, accept, *, query_key=None, page_key=None, retry=True):
        worker = ApiWorker(operation, route_http_errors=False)
        cancelled = self._query_cancel
        self.worker = worker
        results, errors = [], []

        def finished():
            self.worker = None
            worker.deleteLater()
            if self.collection is None or self._closed.is_set():
                return
            key = self._query_key()
            stale_page = page_key is not None and page_key != self._read_key()
            stale_query = query_key is not None and (query_key != key or cancelled.is_set())
            outcome = results[0] if results else None
            if not (stale_page or stale_query):
                if outcome is not None:
                    accept(outcome)
                elif errors and retry and (page_key is None or not self.resident_ready):
                    self._run(operation, accept, query_key=query_key, page_key=page_key, retry=False)
                    return
                elif errors and (page_key is None or not self.resident_ready):
                    self._error("无法加载当前词条，请重新打开工程。")
            if outcome is not None or stale_page:
                self._queue_viewport()
            force = bool(self._callbacks) or self.selection_needs_query()
            if (
                (key[2:] != _DEFAULT_QUERY or force)
                and key != self._result_key
                and (outcome is not None or stale_query)
            ):
                QTimer.singleShot(0, self.request_query)

        worker.result.connect(results.append)
        worker.error.connect(errors.append)
        worker.finished.connect(finished)
        worker.start()

    def _error(self, message):
        self._error_key = self._read_key()
        self.error_changed.emit(message)

    def _clear_error(self):
        self._error_key = None
        self.error_changed.emit("")
