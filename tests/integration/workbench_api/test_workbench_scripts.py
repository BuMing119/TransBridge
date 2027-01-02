"""Exercise the documented SDK scripts on actual, synthetic paged Qt workbenches."""

from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import islice
from threading import Event

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit
import pytest

from tests.integration.gui.test_project_paged_workbench import (
    _CONTEXT,
    _application,
    _begin_open,
    _create_batch_project,
    _services,
    _wait_until,
    _workbench,
)
from tests.plugin_fixtures import write_plugin
from transbridge import sdk as tb
from transbridge.application.projects import ProjectProvisioningRequest, ProjectSourceRequest
from transbridge.persistence.project_store.paths import project_path
from transbridge.sdk.client import Client
from transbridge.sdk.protocol import METHODS
from transbridge.sdk.session import Session
from transbridge.ui.coordinators.workbench_bridge import WorkbenchBridge
from transbridge.ui.coordinators.workbench_dispatch import GuiDispatch
from transbridge.ui.workbench.external_control.port import WindowPort
from transbridge.ui.workbench.translation_table_columns import COL_TRANSLATION

pytestmark = pytest.mark.integration


@dataclass
class _Channel:
    exchange_bytes: Callable[[bytes], bytes]
    close: Callable[[], None]

    def exchange(self, payload, *, timeout):
        return self.exchange_bytes(payload)


class Loopback:
    """Replace only the OS pipe. SDK and bridge still exchange validated protocol frames on a worker."""

    def __init__(self):
        self.started = False

    def __call__(self, launch_id, handler, on_connect, on_disconnect):
        self.launch_id = launch_id
        self.handler = handler
        self.on_connect = on_connect
        self.on_disconnect = on_disconnect
        return self

    def start(self):
        self.started = True

    def close(self):
        self.started = False

    def connect(self, launch_id):
        assert self.started and launch_id == self.launch_id
        self.on_connect()
        return Client(Session(launch_id, _Channel(self.handler, self.on_disconnect)))


def run_script(qapp, callback, *args, timeout=15):
    with ThreadPoolExecutor(max_workers=1) as worker:
        job = worker.submit(callback, *args)
        _wait_until(qapp, job.done, timeout=timeout)
        return job.result()


@contextmanager
def _connected_workbench(tmp_path, monkeypatch, *, sample=False):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    qapp = _application(monkeypatch)
    root = tmp_path / "data"
    database = _sample_project(tmp_path, root) if sample else _create_batch_project(root, tmp_path)[0]
    with _workbench(root, qapp) as (host, coordinator, _):
        failures = _begin_open(host, coordinator, database)
        _wait_until(qapp, lambda: host.project_open_worker is None)
        assert not failures
        preview = host.workbench.preview
        surface = preview.workbench_surface
        _wait_until(qapp, lambda: surface.paging.query_ready)
        transport = Loopback()
        bridge = WorkbenchBridge(host.context, preview, host.workbench, transport_factory=transport)
        try:
            yield qapp, host, surface.table, bridge, transport
        finally:
            bridge.close()


def _sample_project(tmp_path, root):
    originals = ["Dwemer ruins"] * 5 + ["Other"] * 2
    source = write_plugin(
        tmp_path / "Synthetic.esp",
        [(0x800 + index, f"Item{index}", text) for index, text in enumerate(originals)],
    )
    services = _services(root)
    try:
        result = services.gui_project_commands.create_project(
            ProjectProvisioningRequest("Script test", source=ProjectSourceRequest(str(source))), _CONTEXT
        )
        assert result.is_success, result.diagnostics
        return project_path(root, services.project_lifecycle.active.project_ref.identity)
    finally:
        services.close()


def _edit(table, row, text):
    model = table.model()
    assert model.setData(model.index(row, COL_TRANSLATION), text, Qt.ItemDataRole.EditRole)


def test_script_can_read_and_edit_outside_initial_filter_without_selection(tmp_path, monkeypatch):
    with _connected_workbench(tmp_path, monkeypatch, sample=True) as (qapp, host, table, bridge, loopback):
        host.context.set_filter(search_orig="Other")
        _wait_until(qapp, lambda: table.rowCount() == 2 and host.workbench.preview.workbench_surface.paging.query_ready)
        table.clearSelection()
        launch = bridge.start()

        def apply():
            with loopback.connect(launch) as app:
                assert app.info.scope == "window" and app.info.can_edit
                assert set(app.info.capabilities) == {m for m in METHODS if not m.startswith("tasks.")}
                state = app.context.snapshot()
                assert state.selected_count == 0 and state.count == 2
                with app.data.entries.scan(scope="source", page_size=2) as rows:
                    entries = list(rows)
                assert [row.original for row in entries] == ["Dwemer ruins"] * 5 + ["Other"] * 2
                view = app.ops.workbench.filter(clear=True, expected_view=state.view_revision).wait()
                app.ops.workbench.select([entries[0].ref], expected_view=view.view_revision).wait()
                target = app.context.capture_selection(for_edit=True)
                (row,) = target.entries()
                assert row.ref == entries[0].ref
                changes = [tb.TranslationEdit(row.ref, translation="锻莫遗迹")]
                return app.ops.translation.apply(target, changes, operation_id=tb.new_operation_id()).status

        assert run_script(qapp, apply) == "staged"
        assert table.entry_at_row(0).translation == "锻莫遗迹" and host.context.dirty


def test_read_launch_selection_after_reselection_and_unsaved_edit(tmp_path, monkeypatch):
    with _connected_workbench(tmp_path, monkeypatch) as (qapp, host, table, bridge, loopback):
        table.select_rows((0, 250, 599))
        assert table.viewport_rows()[1] < 250
        launch = bridge.start()
        _edit(table, 0, "token 是普通译文")
        table.clearSelection()
        current = (10, 11, 12, 300, 598)
        table.select_rows(current)

        def read():
            with loopback.connect(launch) as app:
                state = app.context.snapshot()
                assert state.selected_count == len(current) and state.dirty
                selected = app.context.capture_selection()
                assert [row.original for row in selected.entries(page_size=2)] == [f"Original {i:03}" for i in current]
                capture = app.context.capture_selection(at="launch")
                assert capture.count == 3
                return [(row.original, row.translation) for row in capture.entries(page_size=1)]

        assert run_script(qapp, read) == [
            ("Original 000", "token 是普通译文"),
            ("Original 250", ""),
            ("Original 599", ""),
        ]
        assert bridge.active
        assert len(host.workbench.preview.selected_row_entry_keys()) == 5

        def read_during_edit():
            with loopback.connect(launch) as app:
                scope = app.context.capture_selection(at="launch")
                return [(row.translation, row.editing) for row in scope.entries()]

        index = table.model().index(250, COL_TRANSLATION)
        table.setCurrentIndex(index)
        table.edit(index)
        _wait_until(qapp, lambda: isinstance(QApplication.focusWidget(), QLineEdit))
        field = QApplication.focusWidget()
        assert table.isAncestorOf(field)
        QTest.keyClicks(field, "private draft")
        try:
            assert run_script(qapp, read_during_edit) == [("token 是普通译文", False), ("", True), ("", False)]
            assert field.hasFocus() and field.text() == "private draft"
        finally:
            QTest.keyClick(field, Qt.Key.Key_Escape)

        source = host.context.active_key
        other = next(key for key in host.context.slots if key != source)
        host.context.activate_slot(other)
        host.context.activate_slot(source)
        assert bridge.active

        def verify_round_trip():
            with loopback.connect(launch) as app:
                with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                    app.context.capture_selection(at="launch")
                assert app.context.snapshot().source_key == source
                assert app.context.capture_selection(at="launch").count == 0

        run_script(qapp, verify_round_trip)


def test_edit_invalidates_a_scan_and_revocation_prevents_another_page(tmp_path, monkeypatch):
    with _connected_workbench(tmp_path, monkeypatch) as (qapp, _, table, bridge, loopback):
        launch = bridge.start()
        first_page = Event()
        proceed = Event()

        def scan():
            with loopback.connect(launch) as app:
                with app.data.entries.scan(scope="source", page_size=1) as rows:
                    assert next(rows).original == "Original 000"
                    first_page.set()
                    assert proceed.wait(10)
                    next(rows)

        for action, error in ((lambda: _edit(table, 1, "human"), "READ_STALE"), (bridge.disconnect, "BINDING_EXPIRED")):
            first_page.clear()
            proceed.clear()
            with ThreadPoolExecutor(max_workers=1) as worker:
                task = worker.submit(scan)
                try:
                    _wait_until(qapp, lambda: task.done() or first_page.is_set())
                    if task.done():
                        task.result()
                    action()
                finally:
                    proceed.set()
                _wait_until(qapp, task.done)
                with pytest.raises(tb.WorkbenchError, match=error):
                    task.result()


def test_fresh_view_revision_does_not_make_old_scan_results_current(tmp_path, monkeypatch):
    with _connected_workbench(tmp_path, monkeypatch, sample=True) as (qapp, _, table, bridge, loopback):
        launch = bridge.start()
        gui = GuiDispatch(table)

        def display():
            with loopback.connect(launch) as app:
                with app.data.entries.scan(scope="source") as rows:
                    old_hits = [row.ref for row in rows if not row.translation]
                assert len(old_hits) == 7
                gui.call(lambda: _edit(table, 0, "手动修改"), lambda: None)
                current = app.context.snapshot()
                for refs in (old_hits, []):
                    with pytest.raises(tb.WorkbenchError, match="READ_STALE"):
                        app.ops.workbench.show_results(refs, title="已过期", expected_view=current.view_revision).wait()
                assert app.context.snapshot().count == 7
                with app.data.entries.scan(scope="source") as rows:
                    new_hits = [row.ref for row in rows if not row.translation]
                refreshed = app.ops.workbench.show_results(
                    new_hits, title="重新分析", expected_view=current.view_revision
                ).wait()
                assert refreshed.count == refreshed.selected_count == 6

        run_script(qapp, display)
        assert table.rowCount() == 6


def test_change_cursor_survives_reconnect_and_reports_lost_history(tmp_path, monkeypatch):
    with _connected_workbench(tmp_path, monkeypatch, sample=True) as (qapp, _, table, bridge, loopback):
        launch = bridge.start()
        gui = GuiDispatch(table)

        def snapshot():
            with loopback.connect(launch) as app:
                return app.context.snapshot().cursor

        cursor = run_script(qapp, snapshot)
        _edit(table, 0, "断开期间修改")

        def observe():
            with loopback.connect(launch) as app:
                changes = app.events.changes_since(cursor)
                assert changes.cursor > cursor and "content" in changes.changes
                for index in range(66):
                    gui.call(lambda: table.selectRow(index % 2), lambda: None)
                    changes = app.events.changes_since(changes.cursor)
                with pytest.raises(tb.WorkbenchError, match="EVENTS_LOST"):
                    app.events.changes_since(cursor)
                fresh = app.context.snapshot()
                assert not app.events.changes_since(fresh.cursor).changes

        run_script(qapp, observe)


@pytest.mark.parametrize("operation", ["select", "focus"])
def test_user_takeover_before_navigation_counts_returns_view_changed(tmp_path, monkeypatch, operation):
    with _connected_workbench(tmp_path, monkeypatch, sample=True) as (qapp, _, table, bridge, loopback):
        launch = bridge.start()
        original = WindowPort.snapshot

        def before_counts(port, check, *, expected_view=None):
            if expected_view is not None:
                port.dispatch.call(lambda: table.selectRow(6), check)
            return original(port, check, expected_view=expected_view)

        monkeypatch.setattr(WindowPort, "snapshot", before_counts)

        def navigate():
            with loopback.connect(launch) as app:
                with app.data.entries.scan(scope="source") as rows:
                    refs = [row.ref for row in rows]
                revision = app.context.snapshot().view_revision
                with pytest.raises(tb.WorkbenchError, match="VIEW_CHANGED"):
                    if operation == "select":
                        app.ops.workbench.select(refs[:2], expected_view=revision).wait()
                    else:
                        app.ops.workbench.focus(refs[1], expected_view=revision).wait()

        run_script(qapp, navigate)
        assert table.currentIndex().row() == 6 and table.selected_row_spans() == ((6, 6),)


def test_group_by_original_show_precise_hits_and_restore_after_script_exit(tmp_path, monkeypatch):
    with _connected_workbench(tmp_path, monkeypatch, sample=True) as (qapp, host, table, bridge, loopback):
        for row, text in enumerate(("甲", "甲", "乙", "丙", "", "丁", "戊")):
            if text:
                _edit(table, row, text)
        preview = host.workbench.preview
        hits = tuple(table.entry_at_row(row).identity for row in range(4))
        revision = host.context.variant_revision
        host.context.set_filter(search_orig="Other")
        _wait_until(qapp, lambda: table.rowCount() == 2 and preview.workbench_surface.paging.query_ready)
        table.focus_row(1, select=True)
        previous = preview.selected_row_entry_keys()
        launch = bridge.start()

        def group():
            with loopback.connect(launch) as app:
                start = app.context.snapshot()
                groups = defaultdict(lambda: defaultdict(list))
                with app.data.entries.scan(scope="source", fields=("original", "translation"), page_size=2) as rows:
                    for row in rows:
                        if row.translation.strip():
                            groups[row.original][row.translation].append(row.ref)
                    refs = [
                        ref
                        for variants in groups.values()
                        if len(variants) >= 3
                        for group in variants.values()
                        for ref in group
                    ]
                    view = app.ops.workbench.show_results(
                        refs, title="同原文多种译法", select="all", focus="first", expected_view=start.view_revision
                    ).wait(timeout=10)
                assert view.count == view.selected_count == len(refs) == 4
                assert view.focused_ref == refs[0]

        def restore():
            with loopback.connect(launch) as app:
                return app.ops.workbench.restore_view(expected_view=app.context.snapshot().view_revision).wait(
                    timeout=10
                )

        run_script(qapp, group)
        assert table.rowCount() == 4 and table.currentIndex().row() == 0
        assert preview.selected_row_entry_keys() == hits
        assert run_script(qapp, restore).count == 2
        assert host.context.filter_state["search_orig"] == "Other"
        assert table.rowCount() == 2 and table.currentIndex().row() == 1
        assert preview.selected_row_entry_keys() == previous
        assert host.context.variant_revision == revision


def test_filter_counts_unselected_rows_and_focus_preserves_multiselection(tmp_path, monkeypatch):
    with _connected_workbench(tmp_path, monkeypatch, sample=True) as (qapp, host, table, bridge, loopback):
        table.select_rows((1, 2, 4))
        expected = tuple(table.entry_at_row(row).identity for row in (0, 1))
        launch = bridge.start()

        def navigate():
            with loopback.connect(launch) as app:
                workbench = app.ops.workbench
                original = app.context.snapshot()
                view = workbench.filter(
                    search_field="original", search_query="Dwemer", expected_view=original.view_revision
                ).wait(timeout=10)
                assert view.count == 5
                scope = app.context.capture_filtered(expected_view=view.view_revision)
                assert scope.count == 5
                refs = [row.ref for row in islice(scope.entries(), 2)]
                with pytest.raises(tb.WorkbenchError, match="VIEW_CHANGED"):
                    workbench.select(refs, mode="replace", expected_view=original.view_revision).wait(timeout=10)
                selected = workbench.select(refs, mode="replace", expected_view=view.view_revision).wait(timeout=10)
                focused = workbench.focus(refs[0], select=False, expected_view=selected.view_revision).wait(timeout=10)
                assert focused.selected_count == 2 and focused.focused_ref == refs[0]
                changes = app.events.changes_since(original.cursor)
                assert changes.cursor > original.cursor and "view" in changes.changes

        run_script(qapp, navigate)
        assert table.rowCount() == 5 and table.currentIndex().row() == 0
        assert host.workbench.preview.selected_row_entry_keys() == expected
        assert not host.context.dirty


def test_captured_rows_stay_fixed_after_clearing_filter_and_changing_selection(tmp_path, monkeypatch):
    with _connected_workbench(tmp_path, monkeypatch, sample=True) as (qapp, host, table, bridge, loopback):
        host.context.set_filter(search_orig="Other")
        _wait_until(qapp, lambda: table.rowCount() == 2 and host.workbench.preview.workbench_surface.paging.query_ready)
        table.clearSelection()
        launch = bridge.start()
        gui = GuiDispatch(table)

        def read():
            with loopback.connect(launch) as app:
                state = app.context.snapshot()
                assert state.count == 2 and state.selected_count == 0
                capture = app.context.capture_filtered(expected_view=state.view_revision)
                view = app.ops.workbench.filter(clear=True, expected_view=state.view_revision).wait()
                assert view.count == 7
                gui.call(lambda: table.selectRow(0), lambda: None)
                assert not list(app.context.capture_selection(at="launch").entries())
                assert [row.original for row in app.context.capture_selection().entries()] == ["Dwemer ruins"]
                assert [row.original for row in capture.entries()] == ["Other", "Other"]

        run_script(qapp, read)
        assert table.rowCount() == 7 and table.currentIndex().row() == 0


def test_fragmented_results_and_explicit_empty_set_do_not_expand_to_source(tmp_path, monkeypatch):
    with _connected_workbench(tmp_path, monkeypatch) as (qapp, host, table, bridge, loopback):
        table.selectRow(587)
        launch = bridge.start()

        def display():
            with loopback.connect(launch) as app:
                workbench = app.ops.workbench
                start = app.context.snapshot()
                with app.data.entries.scan(scope="source", fields=("original",), page_size=100) as rows:
                    hits = [row.ref for row in rows if int(row.original.split()[-1]) % 2 == 0]
                assert len(hits) == 300

                def interrupted():
                    yield from hits
                    raise ValueError("分析中断")

                with pytest.raises(ValueError, match="分析中断"):
                    workbench.show_results(interrupted(), title="未收齐", expected_view=start.view_revision)
                assert app.context.snapshot().view_revision == start.view_revision
                options = {"title": "偶数", "expected_view": start.view_revision, "operation_id": tb.new_operation_id()}
                shown = workbench.show_results([*hits, hits[0]], **options).wait(timeout=10)
                assert shown.count == shown.selected_count == len(hits)
                assert shown.focused_ref == hits[0]
                assert workbench.show_results([*hits, hits[0]], **options).wait(timeout=10) == shown
                with pytest.raises(tb.WorkbenchError, match="OPERATION_CONFLICT"):
                    workbench.show_results([*hits, hits[1]], **options).wait(timeout=10)
                empty = workbench.show_results([], title="无匹配", expected_view=shown.view_revision).wait(timeout=10)
                assert empty.count == empty.selected_count == 0 and empty.focused_ref is None

        run_script(qapp, display)
        assert table.rowCount() == 0 and not table.currentIndex().isValid()
        assert not host.context.dirty


def test_direct_edit_and_partial_undo_are_idempotent_across_script_runs(tmp_path, monkeypatch):
    with _connected_workbench(tmp_path, monkeypatch, sample=True) as (qapp, host, table, bridge, loopback):
        _edit(table, 0, "矮人遗迹")
        revision = host.context.variant_revision
        table.select_rows((0, 1), replace=True)
        launch = bridge.start()
        operation_id = tb.new_operation_id()

        def apply():
            with loopback.connect(launch) as app:
                target = app.context.capture_selection(at="launch", for_edit=True)
                changes = [tb.TranslationEdit(row.ref, translation="锻莫遗迹") for row in target.entries()]
                op = app.ops.translation.apply(target, changes, operation_id=operation_id)
                assert (op.id, op.status, op.count) == (operation_id, "staged", 2)
                duplicate = app.ops.translation.apply(target, changes, operation_id=operation_id)
                assert duplicate.result == op.result
                with pytest.raises(tb.WorkbenchError, match="OPERATION_CONFLICT"):
                    different = [tb.TranslationEdit(changes[0].ref, translation="其他译名")]
                    app.ops.translation.apply(target, different, operation_id=operation_id)

        def undo():
            with loopback.connect(launch) as app:
                assert app.ops.history.status(operation_id).status == "staged"
                undo_id = tb.new_operation_id()
                inverse = app.ops.history.undo(operation_id, operation_id=undo_id)
                assert (inverse.status, inverse.count, inverse.conflict_count) == ("staged", 1, 1)
                assert app.ops.history.undo(operation_id, operation_id=undo_id).result == inverse.result
                assert app.ops.history.status(undo_id).result == inverse.result

        run_script(qapp, apply)
        assert host.context.variant_revision == revision + 1
        assert [table.entry_at_row(i).translation for i in (0, 1)] == ["锻莫遗迹", "锻莫遗迹"]
        _edit(table, 1, "人工修改")
        revision = host.context.variant_revision
        run_script(qapp, undo)
        assert host.context.variant_revision == revision + 1
        assert table.entry_at_row(0).translation == "矮人遗迹"
        assert table.entry_at_row(1).translation == "人工修改"
