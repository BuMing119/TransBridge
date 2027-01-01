from types import SimpleNamespace

from PyQt6.QtCore import Qt
import pytest

from tests.integration.gui import test_project_paged_workbench as paged
from transbridge.application.workbench_filters import FilterState
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.workbench.external_control.navigation import Navigation
from transbridge.ui.workbench.external_control.result_request import ResultRequest, ViewBookmark
from transbridge.ui.workbench.external_control.result_view import ResultView
from transbridge.ui.workbench.external_control.state_reader import StateReader
from transbridge.ui.workbench.resident_rows import RangeResult, ResidentTableRows, ResultScope
from transbridge.ui.workbench.translation_table_columns import COL_ORIGINAL
from transbridge.ui.worker_registry import get_api_worker_registry

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def qapp():
    with pytest.MonkeyPatch.context() as patch:
        yield paged._application(patch)


@pytest.fixture
def bench(tmp_path, qapp):
    root = tmp_path / "data"
    database, _variant = paged._create_batch_project(root, tmp_path)
    with paged._workbench(root, qapp) as (host, coordinator, services):
        failures = paged._begin_open(host, coordinator, database)
        preview = host.workbench.preview
        surface = preview.workbench_surface
        paged._wait_until(qapp, lambda: surface.paging.query_ready and surface.paging.statistics is not None)
        assert not failures
        reader = StateReader(host.context, preview)
        nav = Navigation(host.context, preview, reader)
        results = ResultView(host.context, preview, reader, nav)
        yield SimpleNamespace(
            ctx=host.context,
            commands=services.gui_project_commands,
            coordinator=coordinator,
            preview=preview,
            table=surface.table,
            nav=nav,
            state=reader,
            view=results,
            keys=reader.filtered(),
            wait=lambda predicate: paged._wait_until(qapp, predicate),
        )
        paged._wait_until(qapp, lambda: not get_api_worker_registry().busy)


def test_result_set_uses_current_order_exact_keys_and_restores_offscreen_selection(bench):
    b = bench
    hits = tuple(b.keys[i] for i in (0, 1, 508, 599))
    b.wait(b.nav.filter(search_field="original", search_query="Original 2").ready)
    header = b.table.horizontalHeader()
    header.sectionClicked.emit(COL_ORIGINAL)
    header.sectionClicked.emit(COL_ORIGINAL)
    b.wait(b.state.ready)
    b.nav.select((b.keys[289], b.keys[211]))
    b.nav.focus(b.keys[211])
    b.table.verticalScrollBar().setValue(35)
    original = b.state.selection(), b.state.focus(), b.state.filtered()
    filtered = b.ctx.filter_state
    assert len(original[2]) == 100
    b.wait(b.view.show((*hits, hits[0]), title="<b>异译</b>").ready)
    assert b.state.filtered() == b.state.selection() == tuple(reversed(hits))
    assert b.state.focus() == hits[-1]
    assert b.preview.selected_entry_ids() == ()
    assert b.preview.get_filter_state() == b.ctx.filter_state == FilterState().to_mapping()
    assert b.view.bar.caption.textFormat() == Qt.TextFormat.PlainText
    assert b.view.bar.caption.full_text == "<b>异译</b>"
    assert b.view.bar.indicator.text() == "4 条"
    assert b.view.bar.button.isVisible()
    b.ctx.workspace = SimpleNamespace(last_session={})
    b.coordinator.save_workspace_session()
    assert b.ctx.workspace.last_session["filter_state"] == filtered
    b.wait(b.view.restore().ready)
    assert (b.state.selection(), b.state.focus(), b.state.filtered()) == original
    assert b.table.verticalScrollBar().value() == 35
    assert b.table.sorting == (COL_ORIGINAL, True)
    assert b.ctx.filter_state == filtered
    assert not b.view.bar.isVisible()
    assert not b.ctx.dirty


def test_empty_result_stays_empty_and_a_late_or_invalid_request_keeps_user_selection(bench):
    b = bench
    b.nav.select(b.keys[:2])
    invalid = b.view.show((b.keys[3], b.keys[2].serialize()), title="歧义引用")
    with pytest.raises(WorkbenchError, match="ENTRY_CONFLICT"):
        b.wait(invalid.ready)
    assert b.state.selection() == b.keys[:2]
    pending = b.view.show(b.keys[2:6], title="迟到结果")
    b.nav.select(b.keys[20:24])
    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
        b.wait(pending.ready)
    assert b.state.selection() == b.keys[20:24]
    assert not b.view.bar.isVisible()
    b.wait(b.view.show((), title="零命中").ready)
    assert b.table.rowCount() == 0
    assert b.state.selection() == b.state.filtered() == ()
    assert b.state.focus() is None
    assert b.view.bar.indicator.text() == "0 条"
    b.wait(b.nav.filter(search_query="Original").ready)
    b.wait(b.nav.filter(clear=True).ready)
    assert b.table.rowCount() == 0
    b.view.disown()
    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
        b.view.restore()
    b.view.bar.button.click()
    b.wait(lambda: b.state.ready() and b.table.rowCount() == len(b.keys))
    assert b.state.selection() == b.keys[20:24]


def test_ambiguous_full_identity_rejects_the_whole_publication(qapp):
    a = TranslationEntry("alias", "a", "Same", "", 0, None)
    b = TranslationEntry("alias", "b", "Same", "", 0, None)
    source = RangeResult(ResidentTableRows.index((a, b, b)), {}, ())
    assert source.rows.ambiguous_keys == {b.identity}
    original = ViewBookmark(FilterState(), (None, False), (), None, None, 0, 0)
    scope = ResultScope(frozenset((a.identity, b.identity)), original.filters, original.sort)
    published = []
    request = ResultRequest(source, original, scope, check=lambda: None, publish=published.append)
    with pytest.raises(WorkbenchError, match="ENTRY_CONFLICT"):
        paged._wait_until(qapp, request.ready)
    assert not published


def test_result_view_fails_explicitly_without_a_project_range(tmp_path, qapp):
    with paged._workbench(tmp_path / "data", qapp) as (host, _coordinator, _services):
        preview = host.workbench.preview
        state = StateReader(host.context, preview)
        view = ResultView(host.context, preview, state, Navigation(host.context, preview, state))
        with pytest.raises(WorkbenchError, match="UNAVAILABLE"):
            view.show((), title="无正式来源")
        assert not view.bar.isVisible()


def test_refinements_stay_inside_results_and_only_user_can_restore_after_taking_over(bench):
    b = bench
    b.wait(b.view.show(b.keys[:301], title="初筛").ready)
    b.table.horizontalHeader().sectionClicked.emit(COL_ORIGINAL)
    b.wait(b.state.ready)
    b.ctx.filter_state = {"search_all": "Original 3"}
    b.wait(b.state.ready)
    assert b.state.filtered() == (b.keys[300],)
    assert b.view.bar.indicator.text() == "显示 1 / 301 条"
    b.view.before_navigation()
    b.nav.select((b.keys[300],))
    b.view.adopt()
    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
        b.view.restore()
    b.view.bar.button.click()
    b.wait(lambda: b.state.ready() and not b.view.bar.isVisible())
    assert b.table.sorting == (None, False)
    assert b.state.filtered() == b.keys
    b.ctx.filter_state = {"search_all": "Other"}
    b.wait(b.state.ready)
    assert b.table.rowCount() == 0
    b.wait(b.view.show(b.keys[:4], title="当前来源").ready)
    b.ctx.filter_state = {"search_all": "Original"}
    b.wait(b.state.ready)
    b.ctx.activate_slot(next(key for key in b.ctx.slots if key != b.ctx.active_key))
    b.wait(b.state.ready)
    assert b.table.rowCount() == 300
    assert b.ctx.filter_state["search_all"] == "Other"
    assert not b.view.bar.isVisible()
    assert not b.ctx.dirty


def test_analysis_shows_staleness_and_reports_missing_targets_when_restoring(bench):
    b = bench
    b.wait(b.nav.filter(stages=[0]).ready)
    b.nav.select(b.keys[:2])
    b.nav.focus(b.keys[0])
    b.wait(b.view.show(b.keys[:4], title="变更前").ready)
    edited = b.commands.update_entry(b.keys[0], paged._CONTEXT, translation="人工编辑", stage=3)
    assert edited.is_success
    b.wait(lambda: b.state.ready() and "已过期" in b.view.bar.indicator.text())
    assert b.table.rowCount() == 4
    b.view.bar.button.click()
    b.wait(lambda: "不可见" in b.view.bar.caption.full_text)
    assert b.state.selection() == (b.keys[1],)
    assert b.table.rowCount() == 599
    assert b.ctx.dirty
    b.view.bar.button.click()
    assert not b.view.bar.isVisible()
