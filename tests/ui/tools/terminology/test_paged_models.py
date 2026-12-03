from __future__ import annotations

import threading
import time

from PyQt6.QtCore import Qt, QThreadPool
from PyQt6.QtWidgets import QApplication, QPushButton

from transbridge.application.terminology import CursorStaleError, Page, SnapshotCursor
from transbridge.ui.tools.terminology.history_view import HistoryView
from transbridge.ui.tools.terminology.paged_models import KeysetPagedTableModel, PagedColumn

_APP = QApplication.instance() or QApplication([])


def test_history_status_hides_loading_details_but_restores_empty_and_comparison_messages() -> None:
    model = KeysetPagedTableModel(lambda _ref, _request: Page((), "snapshot"), (PagedColumn("v", "版本", str),))
    view = HistoryView(model)
    try:
        generation = model.set_query("ref")
        assert view.status.text() == "尚无已发布版本。"
        assert model.accept_page(generation, Page(("v1",), "snapshot"))
        assert view.status.isHidden()
        view.set_status("比较完成：共 2 项变化。")
        assert not view.status.isHidden()
        assert "2 项变化" in view.status.text()
        model.clear()
        assert not view.status.isHidden()
        assert view.status.text() == "尚无已发布版本。"
    finally:
        model.close()
        view.close()


def test_history_restore_requires_selected_version_and_keeps_its_complete_id():
    model = KeysetPagedTableModel(lambda _ref, _request: Page((), "snapshot"), (PagedColumn("v", "版本", str),))
    view = HistoryView(model)
    requested = []
    view.restore_requested.connect(requested.append)
    restore = next(button for button in view.selection_bar.findChildren(QPushButton) if "创建新版" in button.text())
    version_id = "v-" + "0" * 2100 + "-original"
    try:
        model.accept_page(model.generation, Page((version_id,), "snapshot"))
        assert view.table.parentWidget().objectName() == "tbTableSurface"
        assert not view.table.showGrid() and not view.table.alternatingRowColors()
        assert model.index(0, 0).data(Qt.ItemDataRole.ToolTipRole) == version_id
        view.table.selectRow(0)
        assert not view.selection_bar.isHidden()
        restore.click()
        assert requested == [version_id]
        view.table.clearSelection()
        assert view.selection_bar.isHidden() and view.table.currentIndex().isValid()
        restore.click()
        assert requested == [version_id]
    finally:
        model.close()
        view.close()


def _cursor(snapshot: str, query: str, identity: str) -> SnapshotCursor:
    return SnapshotCursor(snapshot, query, (identity,), identity)


def test_model_discards_old_generation_and_keeps_bounded_visible_pages() -> None:
    model = KeysetPagedTableModel(
        lambda _ref, _request: Page((), "snapshot"),
        (PagedColumn("value", "值", str),),
        page_size=2,
        max_cached_pages=2,
    )
    first = model.set_query("ref-a")
    second = model.set_query("ref-b")

    assert not model.accept_page(first, Page(("old",), "snapshot"))
    assert model.accept_page(second, Page(("a", "b"), "snapshot", _cursor("snapshot", "all", "b")))
    assert model.accept_page(second, Page(("c", "d"), "snapshot", _cursor("snapshot", "all", "d")))
    assert model.accept_page(second, Page(("e",), "snapshot"))

    assert model.cached_page_count == 2
    assert model.rowCount() == 3
    assert [model.index(row, 0).data() for row in range(model.rowCount())] == ["c", "d", "e"]
    model.close()


def test_cursor_stale_clears_old_snapshot_and_requests_a_new_first_page() -> None:
    requests = []

    def load(ref, request):
        requests.append((ref, request.cursor))
        return Page((), "new-snapshot")

    model = KeysetPagedTableModel(load, (PagedColumn("value", "值", str),))
    generation = model.set_query("ref")
    model.accept_page(
        generation,
        Page(("old",), "old-snapshot", _cursor("old-snapshot", "all", "old")),
    )
    restarted = []
    model.cursor_restarted.connect(lambda: restarted.append(True))

    assert model.accept_error(generation, CursorStaleError("CURSOR_STALE"))
    assert model.generation == generation + 1
    assert model.rowCount() == 0
    assert restarted == [True]
    model.close()


def test_close_releases_query_ownership_and_rejects_late_results() -> None:
    model = KeysetPagedTableModel(lambda _ref, _request: Page((), "snapshot"), (PagedColumn("v", "值", str),))
    generation = model.set_query("ref")
    model.close()

    assert model.closed
    assert not model.accept_page(generation, Page(("late",), "snapshot"))
    assert model.rowCount() == 0


def test_query_replacement_during_load_runs_new_query_and_settles() -> None:
    first_started = threading.Event()
    release_first = threading.Event()
    pool = QThreadPool()

    def load(ref, _request):
        if ref == "old":
            first_started.set()
            assert release_first.wait(3)
        return Page((ref,), f"snapshot-{ref}")

    model = KeysetPagedTableModel(load, (PagedColumn("value", "值", str),), thread_pool=pool)
    try:
        model.set_query("old")
        assert first_started.wait(2)
        model.set_query("new")
        release_first.set()
        deadline = time.monotonic() + 2
        while model.is_loading and time.monotonic() < deadline:
            _APP.processEvents()
            time.sleep(0.005)
        assert not model.is_loading
        assert [model.index(row, 0).data() for row in range(model.rowCount())] == ["new"]
    finally:
        release_first.set()
        model.close()
        pool.waitForDone(3000)
