# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Two grants share one live Qt table, its bookmark and a single exit button."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from tests.integration.gui import test_external_results as external
from transbridge.application.workbench_api.scopes import Grant
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.coordinators.workbench_dispatch import GuiDispatch
from transbridge.ui.workbench.external_control.port import WindowPort

qapp = external.qapp
bench = external.bench
pytestmark = pytest.mark.integration


@pytest.fixture
def sessions(bench):
    dispatch = GuiDispatch(bench.preview)

    def connect():
        return WindowPort(
            Grant(bench.state.binding(), (), window_bound=True),
            ctx=bench.ctx,
            state=bench.state,
            navigation=bench.nav,
            results=bench.view,
            dispatch=dispatch,
        )

    return connect(), connect()


def _navigate(bench, port, method, keys=(), **options):
    params = {"expected_view": bench.state.view_revision(), **options}
    with ThreadPoolExecutor(max_workers=1) as worker:
        job = worker.submit(port.change_view, f"workbench.{method}", params, keys, port.grant.check)
        bench.wait(job.done)
        return job.result()


def test_only_the_launch_that_installed_a_result_can_navigate_replace_or_restore_it(bench, sessions):
    first, second = sessions
    bench.nav.select(bench.keys[4:6])
    _navigate(bench, first, "show_results", bench.keys[:3], title="第一组")
    assert tuple(second.keys("filtered", second.grant.check)) == bench.keys[:3]
    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
        _navigate(bench, second, "restore_view")
    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
        _navigate(bench, second, "show_results", bench.keys[10:20], title="第二组")
    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
        _navigate(bench, second, "select", bench.keys[:1], mode="replace")
    assert bench.state.selection() == bench.keys[:3]
    assert bench.view.bar.caption.full_text == "第一组"
    second.disown_results()
    _navigate(bench, first, "select", bench.keys[:1], mode="replace")
    _navigate(bench, first, "show_results", bench.keys[:2], title="第一组复核")
    _navigate(bench, first, "restore_view")
    assert not bench.view.bar.isVisible()
    assert bench.state.filtered() == bench.keys
    assert bench.state.selection() == bench.keys[4:6]


def test_another_grant_cannot_preempt_pending_publication_and_the_user_can_always_exit(bench, sessions):
    first, second = sessions
    pending = bench.view.show(bench.keys[:2], title="准备结果", owner=first.grant.id)
    with pytest.raises(WorkbenchError, match="BUSY"):
        _navigate(bench, second, "show_results", bench.keys[2:4], title="其他结果")
    with pytest.raises(WorkbenchError, match="BUSY"):
        _navigate(bench, second, "filter", clear=True)
    second.disown_results()
    bench.wait(pending.ready)
    assert bench.state.filtered() == bench.keys[:2]
    replacing = bench.view.show(bench.keys[4:6], title="尚未展示", owner=first.grant.id)
    bench.view.bar.button.click()
    first.disown_results()
    second.disown_results()
    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
        replacing.ready()
    bench.wait(lambda: not bench.view.bar.isVisible())
    assert bench.state.filtered() == bench.keys


def test_releasing_the_owner_keeps_its_installed_result_for_manual_exit(bench, sessions):
    first, second = sessions
    _navigate(bench, first, "show_results", bench.keys[:3], title="保留")
    first.disown_results()
    for session in (first, second):
        with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
            _navigate(bench, session, "restore_view")
    assert bench.state.filtered() == bench.keys[:3]
    bench.view.bar.button.click()
    bench.wait(lambda: not bench.view.bar.isVisible())
    _navigate(bench, second, "show_results", bench.keys[8:10], title="另一会话")
    first.disown_results()
    _navigate(bench, second, "restore_view")
    assert bench.state.filtered() == bench.keys


def test_abandoned_and_failed_pending_requests_do_not_lock_the_next_grant(bench, sessions, monkeypatch):
    first, second = sessions
    failed = bench.view.show((bench.keys[0].serialize(),), title="丢失目标", owner=first.grant.id)
    with pytest.raises(WorkbenchError, match="ENTRY_CONFLICT"):
        bench.wait(failed.ready)
    pending = bench.view.show(bench.keys[:2], title="撤销连接", owner=second.grant.id)
    second.disown_results()
    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
        pending.ready()

    cancelled = Event()
    show = bench.view.show

    def interrupt(*args, **kwargs):
        request = show(*args, **kwargs)
        cancelled.set()
        return request

    def check():
        if cancelled.is_set():
            raise WorkbenchError("CANCELLED")

    with monkeypatch.context() as patch:
        patch.setattr(bench.view, "show", interrupt)
        params = {"expected_view": bench.state.view_revision(), "title": "脚本停止"}
        with pytest.raises(WorkbenchError, match="CANCELLED"):
            first.change_view("workbench.show_results", params, bench.keys[:1], check)
    _navigate(bench, second, "show_results", bench.keys[5:7], title="下一次")
    assert bench.state.filtered() == bench.keys[5:7]
