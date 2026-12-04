"""Exercise delayed reads and same-account re-login from the string page."""

from types import SimpleNamespace
from unittest.mock import Mock

from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMainWindow
import pytest

from tests.ui.test_paratranz_panel_polish import patch_workers as patch_workers
from tests.ui.test_paratranz_query_context import _FILES, _ROWS, _Worker
from transbridge.application.ports.paratranz import ExternalServiceCategory, ExternalServiceError
from transbridge.ui.context import AppContext
from transbridge.ui.paratranz import strings_tab
from transbridge.ui.paratranz.widget import ParaTranzWidget
from transbridge.ui.shell.paratranz_auth import ParaTranzAuthNotice
from transbridge.ui.workers import ApiWorker, get_http_error_bus


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def page(app, monkeypatch):
    config = SimpleNamespace(token="first", base_url="https://example.invalid/api", user_id=12)
    monkeypatch.setattr("transbridge.ui.context.ParatranzConfig.create_or_load", lambda: config)
    monkeypatch.setattr(strings_tab, "ApiWorker", _Worker)
    context = AppContext()
    context.current_user = {"id": 12}
    widget = strings_tab.StringsTab(context)
    context.current_project = {"id": 7, "name": "Original", "_members": [{"uid": 12, "permission": 3}]}
    widget._workers[0].result.emit(_FILES)
    widget._workers[1].result.emit(_ROWS)
    widget.show()
    yield context, widget
    widget.close()
    widget.deleteLater()
    context.deleteLater()
    app.processEvents()


def _begin_relogin(ctx, tab):
    tab._file_combo.setCurrentIndex(1)
    tab._stage_combo.setCurrentIndex(1)
    tab._page_spin.setValue(3)
    query = tab._query_options()
    assert query["page"] == 3 and query["file_id"] == 10
    tab.load_strings()
    worker = tab._workers[-1]
    unauth = ExternalServiceError(ExternalServiceCategory.AUTHENTICATION, "expired", status=401)
    tab._workers[0].exception.emit(unauth)
    worker.exception.emit(unauth)
    assert tab.has_relogin_action() and tab._query_status.text() == "登录已失效"
    assert str(unauth) in tab._query_status.message and tab._feedback._details.isEnabled()
    callbacks = []
    bus = get_http_error_bus()

    def request(context, verified):
        assert context is ctx
        callbacks.append(verified)

    bus.relogin_requested.connect(request)
    try:
        tab._feedback.login.click()
    finally:
        bus.relogin_requested.disconnect(request)
    (verified,) = callbacks
    return query, verified


@pytest.mark.parametrize("change", ["same-account", "other-account", "other-endpoint", "different-project"])
def test_retry_after_verified_login_only_restores_original_scope(page, change):
    ctx, tab = page
    query, verified = _begin_relogin(ctx, tab)
    uid = 13 if change == "other-account" else 12
    endpoint = "https://other.invalid/api" if change == "other-endpoint" else ctx.config.base_url
    ctx.config = SimpleNamespace(token="replacement", base_url=endpoint, user_id=uid)
    assert ctx.current_project is None
    ctx.current_user = {"id": uid}
    if change == "different-project":
        ctx.current_project = {"id": 8}
    before = len(tab._workers)
    verified(ctx.config, ctx.current_user)
    if change == "same-account":
        assert ctx.current_project["id"] == 7 and "_members" not in ctx.current_project
        assert len(tab._workers) == before + 2
        tab._workers[-2].result.emit(_FILES)
        tab._workers[-1].result.emit(_ROWS)
        assert tab._query_options() == tab._loaded_query == query
    else:
        assert len(tab._workers) == before
    assert not tab.has_relogin_action()


@pytest.fixture
def recovering_panel(app, monkeypatch):
    config = SimpleNamespace(token="first", base_url="https://example.invalid/api", user_id=12)
    monkeypatch.setattr("transbridge.ui.context.ParatranzConfig.create_or_load", lambda: config)
    ctx = AppContext()
    ctx.current_user = {"id": 12}
    root = ParaTranzWidget(ctx)
    host = QMainWindow()
    host.context = ctx
    tools = Mock()
    host.auth = ParaTranzAuthNotice(host, tools, host.statusBar(), root)
    tab = root._strings
    try:
        root.show()
        ctx.current_project = {"id": 7, "name": "Original"}
        root._tabs.setCurrentWidget(tab)
        tab._workers[0].result.emit(_FILES)
        tab._workers[1].result.emit(_ROWS)
        query, _ = _begin_relogin(ctx, tab)
        yield ctx, root._project_panel, tab, query, tools.show_ui_settings.call_args.kwargs
    finally:
        root.close()
        root.deleteLater()
        host.deleteLater()
        ctx.deleteLater()
        app.processEvents()


_PROJECTS = [{"id": 7, "name": "Original"}, {"id": 8, "name": "Other"}]


@pytest.mark.parametrize("bound_id", [7, 8])
@pytest.mark.parametrize("list_first", [True, False])
@pytest.mark.usefixtures("patch_workers")
def test_bound_project_list_and_verified_login_restore_same_query(recovering_panel, monkeypatch, bound_id, list_first):
    ctx, panel, tab, query, callbacks = recovering_panel
    monkeypatch.setattr(panel, "_bound_project_id", lambda: bound_id)
    ctx.config = SimpleNamespace(token="replacement", base_url=ctx.config.base_url, user_id=12)
    project_list = panel._workers[-1]
    if list_first:
        project_list.result.emit(_PROJECTS)
        assert ctx.current_project is None
    ctx.current_user = {"id": 12}
    callbacks["on_verified"](ctx.config, ctx.current_user)
    if not list_first:
        project_list.result.emit(_PROJECTS)
    assert ctx.current_project["id"] == 7
    assert panel._list.currentItem().text() == "Original"
    tab._workers[-2].result.emit(_FILES)
    tab._workers[-1].result.emit(_ROWS)
    assert tab._loaded_query == tab._query_options() == query


@pytest.mark.parametrize("outcome", ["manual-selection", "other-account", "verification-failed"])
@pytest.mark.usefixtures("patch_workers")
def test_finished_login_allows_manual_selection_and_default_binding(recovering_panel, monkeypatch, outcome):
    ctx, panel, tab, query, callbacks = recovering_panel
    bound_id = 7 if outcome == "manual-selection" else 8
    monkeypatch.setattr(panel, "_bound_project_id", lambda: bound_id)
    uid = 13 if outcome == "other-account" else 12
    ctx.config = SimpleNamespace(token="replacement", base_url=ctx.config.base_url, user_id=uid)
    panel._workers[-1].result.emit(_PROJECTS)
    assert ctx.current_project is None
    if outcome == "manual-selection":
        panel._list.setCurrentRow(1)
        assert ctx.current_project["id"] == 8
    if outcome != "verification-failed":
        ctx.current_user = {"id": uid}
        callbacks["on_verified"](ctx.config, ctx.current_user)
    callbacks["on_verification_finished"]()
    assert ctx.current_project["id"] == 8
    assert panel._list.currentItem().text() == "Other"
    assert tab._query_options() != query


def test_delay_is_inline_cancelable_and_retains_server_deadline(page, monkeypatch):
    ctx, tab = page
    params = []

    def make_api(**options):
        def read(_pid, **kwargs):
            params.append((options, kwargs["cancellation"]))
            return []

        return SimpleNamespace(list_strings=read, close=lambda: None)

    monkeypatch.setattr(strings_tab, "ParatranzStringsAPI", make_api)
    tab.load_strings()
    worker = tab._workers[-1]
    worker.call()
    opts, cancellation = params[-1]
    opts["retry_wait"](3)
    assert tab._feedback.cancel.isHidden() and "加载" in tab._query_status.text()
    opts["cooldown"].defer(60)
    opts["retry_wait"](60)
    assert tab._feedback.cancel.isVisible() and "1 分钟" in tab._query_status.message
    tab._feedback.cancel.click()
    assert cancellation.is_cancelled and "已取消" in tab._query_status.text()
    worker.result.emit(_ROWS)
    assert not tab._strings
    tab._query_btn.click()
    tab._workers[-1].call()
    assert params[-1][0]["cooldown"] is opts["cooldown"] and opts["cooldown"].remaining() > 0
    opts["retry_wait"](50)
    assert tab._feedback.cancel.isHidden()
    limited = ExternalServiceError(ExternalServiceCategory.RATE_LIMITED, "slow down", status=429, retry_after=120)
    tab._workers[-1].exception.emit(limited)
    assert "可于" in tab._query_status.message and tab._feedback.cancel.isHidden()
    assert str(limited) in tab._query_status.message
    ctx.config = SimpleNamespace(token="new", base_url=ctx.config.base_url, user_id=42)
    ctx.current_project = {"id": 8}
    tab._workers[-1].call()
    assert params[-1][0]["cooldown"] is not opts["cooldown"]


def test_cancel_wakes_actual_query_worker_and_releases_it(page, monkeypatch):
    _ctx, tab = page
    monkeypatch.setattr(strings_tab, "ApiWorker", ApiWorker)

    def make_api(**options):
        def read(_pid, *, cancellation, **_query):
            options["retry_wait"](60)
            assert cancellation.wait(3)
            cancellation.raise_if_cancelled()

        return SimpleNamespace(list_strings=read, close=lambda: None)

    monkeypatch.setattr(strings_tab, "ParatranzStringsAPI", make_api)
    tab.load_strings()
    worker = tab._workers[-1]
    for _ in range(100):
        QTest.qWait(10)
        if tab._feedback.cancel.isVisible():
            break
    assert tab._feedback.cancel.isVisible()
    tab._feedback.cancel.click()
    assert worker.wait(2_000)
    QTest.qWait(10)
    assert worker not in tab._workers and tab._query_status.text() == "查询已取消"
