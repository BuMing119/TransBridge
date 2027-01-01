from contextlib import closing
import logging
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtTest import QSignalSpy
from PyQt6.QtWidgets import QApplication, QMainWindow
import pytest

from transbridge.application.ports.paratranz import ExternalServiceCategory, ExternalServiceError
from transbridge.application.security.diagnostic_logging import DiagnosticLogFormatter
from transbridge.ui.paratranz import export_tab
from transbridge.ui.shell import tool_windows
from transbridge.ui.shell.paratranz_auth import ParaTranzAuthNotice
from transbridge.ui.workers import ApiWorker, ParaTranzOperation, get_http_error_bus


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


class _Context(QObject):
    config_changed = pyqtSignal(object)
    project_selected = pyqtSignal(object)
    paratranz_permissions_changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.config = SimpleNamespace(token="fixture", base_url="https://example.invalid", user_id=1)
        self.current_project = {"id": 17}

    def is_member(self):
        return True

    def is_admin(self):
        return True


def error(status):
    category = ExternalServiceCategory.AUTHENTICATION if status == 401 else ExternalServiceCategory.AUTHORIZATION
    return ExternalServiceError(category, "请求被拒绝", status=status)


def failing(exc):
    def fail(*_args, **_kwargs):
        raise exc

    return fail


def test_worker_buses_are_recreated_with_the_application():
    script = """
import gc
from PyQt6 import sip
from PyQt6.QtWidgets import QApplication
from transbridge.ui.workers import get_api_status_bus, get_http_error_bus

app = QApplication([])
old = [get_http_error_bus(), get_api_status_bus()]
del app
gc.collect()
assert all(sip.isdeleted(bus) for bus in old)
app = QApplication([])
assert all(bus.parent() is app for bus in (get_http_error_bus(), get_api_status_bus()))
"""
    subprocess.run(
        [sys.executable, "-c", script], check=True, timeout=10, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    )


def test_current_401_shows_one_user_initiated_login_action_and_ignores_late_results(app):
    host = QMainWindow()
    context = host.context = _Context()
    tools = Mock()
    page = Mock()
    page.has_relogin_action.return_value = False
    notice = ParaTranzAuthNotice(host, tools, host.statusBar(), page)
    exc = error(401)
    failed = Mock()
    worker = ApiWorker(ParaTranzOperation(context.config, failing(exc), failed))
    local = QSignalSpy(worker.error)
    try:
        worker.run()
        worker.run()
        tools.show_ui_settings.assert_not_called()
        assert not notice.button.isHidden() and not host.statusBar().isHidden()
        assert notice.button.property("tbSemanticState") == "primary"
        assert failed.call_count == 2 and not len(local)
        page.has_relogin_action.return_value = True
        get_http_error_bus().inline_auth_changed.emit(context)
        assert notice.button.isHidden() and host.statusBar().isHidden()
        page.has_relogin_action.return_value = False
        get_http_error_bus().inline_auth_changed.emit(context)
        notice.button.click()
        tools.show_ui_settings.assert_called_once()
        assert tools.show_ui_settings.call_args.args == ("paratranz",)
        tools.show_ui_settings.call_args.kwargs["on_verified"](context.config, {"id": 1})
        worker.run()
        assert notice.button.isHidden()
        later = ApiWorker(ParaTranzOperation(context.config, failing(exc)))
        context.config.token = "replacement"
        later.run()
        assert notice.button.isHidden()
    finally:
        host.deleteLater()
        app.processEvents()


@pytest.mark.parametrize(
    ("scoped", "route", "exc"),
    [
        (True, True, error(403)),
        (True, True, RuntimeError("API Error 403: forbidden")),
        (True, True, RuntimeError("API Error 401: not a service error")),
        (True, False, error(401)),
        (False, True, RuntimeError("API Error 401: another service")),
        (False, True, error(401)),
    ],
)
def test_service_errors_keep_local_type_and_message_without_requesting_login(app, scoped, route, exc):
    operation = failing(exc)
    if scoped:
        operation = ParaTranzOperation(_Context().config, operation)
    worker = ApiWorker(operation, route_http_errors=route)
    routed = QSignalSpy(get_http_error_bus().paratranz_unauthorized)
    typed = QSignalSpy(worker.exception)
    messages = QSignalSpy(worker.error)
    worker.run()
    assert not len(routed)
    assert typed[0][0] is exc
    if scoped:
        assert str(exc) not in messages[0][0]
        assert "status=" not in messages[0][0]
    else:
        assert messages[0] == [str(exc)]


def test_export_denied_metadata_keeps_local_permission_error_and_refresh(app, monkeypatch):
    context = _Context()
    page = export_tab.ExportTab(context)
    monkeypatch.setattr(ApiWorker, "start", lambda self: self.run())
    monkeypatch.setattr(
        export_tab, "ParatranzExportAPI", lambda **_: SimpleNamespace(get_latest_artifact=failing(error(403)))
    )
    routed = QSignalSpy(get_http_error_bus().paratranz_unauthorized)
    try:
        context.project_selected.emit(context.current_project)
        assert "下载权限" in page._info_status.text() and "403" not in page._info_status.text()
        assert page._refresh_btn.isEnabled() and not len(routed)
    finally:
        page.close()


@pytest.mark.parametrize(
    ("category", "status", "reason", "unknown"),
    [
        (ExternalServiceCategory.AUTHORIZATION, 403, "权限", False),
        (ExternalServiceCategory.CONFLICT, 409, "冲突", False),
        (ExternalServiceCategory.RATE_LIMITED, 429, "12 秒", False),
        (ExternalServiceCategory.TIMEOUT, 408, "超时", True),
        (ExternalServiceCategory.TRANSPORT, None, "网络", True),
        (ExternalServiceCategory.UNAVAILABLE, 503, "暂时", True),
        (ExternalServiceCategory.CANCELLED, None, "取消", True),
    ],
)
def test_remote_write_feedback_keeps_cause_but_no_raw_details(app, category, status, reason, unknown):
    exc = ExternalServiceError(category, "raw response", status=status, retry_after=12, request_id="ABC-12")
    worker = ApiWorker(ParaTranzOperation(_Context().config, failing(exc), write_target="文件是否已上传"))
    messages = QSignalSpy(worker.error)
    worker.run()
    assert len(messages) == 1
    message = messages[0][0]
    assert reason in message and "raw response" not in message and "ABC-12" not in message and "status=" not in message
    assert ("还不能确认文件是否已上传" in message) is unknown


def test_private_mail_logs_contain_only_delivery_metadata(app, tmp_path):
    private = "synthetic private message 1291"
    path = tmp_path / "application.log"
    logger = logging.getLogger("transbridge.ui.workers")
    previous = logger.level

    def disconnect():
        raise ExternalServiceError(ExternalServiceCategory.TRANSPORT, private) from ValueError(private)

    with closing(logging.FileHandler(path, encoding="utf-8")) as file:
        file.setFormatter(DiagnosticLogFormatter("%(asctime)s %(message)s"))
        logger.addHandler(file)
        logger.setLevel(logging.INFO)
        try:
            for operation in (lambda: {"content": private}, disconnect):
                fn = ParaTranzOperation(_Context().config, operation, private_mail=True, recipient_id=17)
                ApiWorker(fn).run()
        finally:
            logger.removeHandler(file)
            logger.setLevel(previous)

    text = path.read_text(encoding="utf-8")
    assert text.count("recipient=17") == 2 and "待核实" in text and "已发送" in text
    assert private not in text and "fixture" not in text


@pytest.mark.parametrize("action", ["_trigger_export", "_download_artifacts"])
@pytest.mark.parametrize("status", [401, 403])
def test_export_failure_releases_buttons_and_only_offers_login_for_401(app, monkeypatch, action, status):
    context = _Context()
    page = export_tab.ExportTab(context)
    monkeypatch.setattr(ApiWorker, "start", lambda self: self.run())
    monkeypatch.setattr(export_tab, "ParatranzExportAPI", lambda **_: SimpleNamespace(get_latest_artifact=lambda _: {}))
    monkeypatch.setattr(export_tab.QFileDialog, "getSaveFileName", lambda *args: ("unused.zip", ""))
    monkeypatch.setattr(export_tab, "choose_artifact_destination", lambda _: "unused.zip")
    operation = failing(error(status))
    monkeypatch.setattr(
        export_tab,
        "ArtifactWorkflow",
        lambda _: SimpleNamespace(trigger_and_download=operation, download_existing=operation),
    )
    popup = Mock()
    monkeypatch.setattr(export_tab.QMessageBox, "critical", popup)
    routed = QSignalSpy(get_http_error_bus().paratranz_unauthorized)
    try:
        context.project_selected.emit(context.current_project)
        getattr(page, action)()
        assert page._trigger_btn.isEnabled() and page._download_btn.isEnabled() and not page._busy
        assert len(routed) == int(status == 401)
        if action == "_download_artifacts" and status == 403:
            assert "下载权限" in popup.call_args.args[-1]
        else:
            popup.assert_not_called()
            assert ("登录已失效" if status == 401 else "下载权限") in page._status_lbl.toolTip()
    finally:
        page.close()


@pytest.mark.parametrize("outcome", ["cancel", "stale", "invalid", "network-error", "verified"])
def test_relogin_requires_saved_settings_and_matching_verified_user(app, monkeypatch, outcome):
    user = {"id": 7}
    context = _Context()
    context.config.copy_for_execution = lambda: SimpleNamespace(**vars(context.config))
    context.config.save_to_file = Mock()
    context.current_user = {"id": 7}
    context.config.user_id = 7
    host = SimpleNamespace(
        context=context,
        workers=[],
        show_message=Mock(),
        ui_foundation=SimpleNamespace(theme=None, config=None, registry=None, locale=None),
    )
    windows = tool_windows.ToolWindows(host)
    monkeypatch.setattr(windows, "refresh_open_dictionary", Mock())
    monkeypatch.setattr(ApiWorker, "start", lambda self: None)
    monkeypatch.setattr("transbridge.config.llm.LLMConfig.load_from_file", lambda: None)

    class Settings:
        def __init__(self, *args, initial_section, on_paratranz_saved, **_kwargs):
            assert initial_section == "paratranz"
            self.save = on_paratranz_saved

        def exec(self):
            if outcome != "cancel":
                self.save(context.config)
                return 1
            return 0

    monkeypatch.setattr("transbridge.ui.settings_dialog.SettingsDialog", Settings)
    verified = Mock()
    finished = Mock()
    windows.show_ui_settings("paratranz", on_verified=verified, on_verification_finished=finished)
    verified.assert_not_called()
    if outcome == "cancel":
        assert not host.workers
        finished.assert_called_once_with()
        return
    finished.assert_not_called()
    if outcome == "stale":
        context.config.token = "changed"
    if outcome == "network-error":
        host.workers[0].error.emit("offline")
    else:
        host.workers[0].result.emit({} if outcome == "invalid" else user)
    host.workers[0].finished.emit()
    finished.assert_called_once_with()
    if outcome == "verified":
        verified.assert_called_once_with(context.config, user)
    else:
        verified.assert_not_called()


def test_stale_login_completion_does_not_resume_a_newer_project_recovery(app):
    host = QMainWindow()
    context = host.context = _Context()
    tools, page = Mock(), Mock()
    notice = ParaTranzAuthNotice(host, tools, host.statusBar(), page)
    first, second = Mock(), Mock()
    try:
        notice._relogin(context, first)
        old = tools.show_ui_settings.call_args.kwargs
        notice._relogin(context, second)
        latest = tools.show_ui_settings.call_args.kwargs
        page.set_project_recovery_pending.reset_mock()
        old["on_verified"](context.config, {"id": 1})
        old["on_verification_finished"]()
        first.assert_not_called()
        page.set_project_recovery_pending.assert_not_called()
        latest["on_verification_finished"]()
        page.set_project_recovery_pending.assert_called_once_with(False)
        latest["on_verified"](context.config, {"id": 1})
        second.assert_not_called()
    finally:
        host.deleteLater()
        app.processEvents()
