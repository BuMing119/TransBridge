# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reach the optional authorization dialog through the actual main-window menu."""

import os
from pathlib import Path
from threading import Event
from types import SimpleNamespace

from PyQt6.QtCore import QSettings, Qt
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QPushButton
import pytest

from tests.ui.test_project_creation_reuse import _until, shared_plugin_window as window_fixture
from transbridge.config.llm import LLMConfig
from transbridge.ui import main_window
from transbridge.ui.tools.smart_assistant.codex_dialog import CodexDialog
from transbridge.ui.tools.smart_assistant.panel_header import AssistantPanelHeader

shared_plugin_window = window_fixture
pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows desktop launcher")]


@pytest.fixture(autouse=True)
def desktop(tmp_path, monkeypatch, request):
    """Isolate all local state before the synthetic project and real window are created."""
    mode = getattr(request, "param", "development")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr("transbridge.config.paths.default_data_path", lambda: tmp_path / "settings")
    monkeypatch.setattr(LLMConfig, "load_from_file", lambda *args, **kwargs: LLMConfig())
    monkeypatch.setattr("transbridge.ui.tools.smart_assistant.panel.set_window_app_user_model_id", lambda *_: False)
    monkeypatch.setattr("transbridge.ui.tools.smart_assistant.panel.SmartAssistantPanel._init_skills", lambda _: None)
    settings = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr("transbridge.ui.tools.smart_assistant.chat_widget.QSettings", lambda *_: settings)
    monkeypatch.setattr(main_window, "sys", SimpleNamespace(frozen=mode == "installed"))
    monkeypatch.delenv("TRANSBRIDGE_WORKBENCH_API", raising=False)
    if mode != "disabled":
        monkeypatch.setenv("TRANSBRIDGE_WORKBENCH_API", "1")
    monkeypatch.setenv("TRANSBRIDGE_WORKBENCH_EDITS", "1" if mode == "edits" else "0")
    monkeypatch.setenv("TRANSBRIDGE_CODEX", "0")
    listeners, urls = [], []

    class LocalListener:
        def __init__(self, session, report):
            self.grant = session.grant
            self.report = report
            self.closed = Event()
            listeners.append(self)

        def start(self):
            self.report("等待连接")

        def close(self):
            self.closed.set()

    monkeypatch.setattr("transbridge.infra.workbench_ipc.listener.Listener", LocalListener)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: urls.append(url) or False)
    yield listeners
    # shared_plugin_window has now closed its real MainWindow, even if a grant was still active.
    for listener in listeners:
        assert listener.grant.revoked.is_set()
        assert listener.closed.wait(3)
    assert not urls


def _assistant_header(window):
    action = window.operation_menu.smart_assistant
    assert action.isEnabled()
    action.trigger()
    panel = window.tool_windows.assistant_panel
    _until(lambda: panel.isVisible() and panel.chat.session_ready)
    header = panel.findChild(AssistantPanelHeader)
    assert header.isVisible() and not header.model_configured
    return header


def _authorization(window):
    header = _assistant_header(window)
    (button,) = [item for item in header.findChildren(QPushButton) if item.text() == "在 Codex 中打开"]
    assert button.isVisible() and button.isEnabled() and button.focusPolicy() & Qt.FocusPolicy.TabFocus
    button.setFocus()
    QTest.keyClick(button, Qt.Key.Key_Space)
    dialog = window.findChild(CodexDialog)
    assert dialog is not None and dialog.isVisible()
    assert not window.workbench_bridge.active
    return dialog


@pytest.mark.parametrize("desktop", ["disabled", "installed"], indirect=True)
def test_default_and_unreleased_build_keep_the_assistant_without_external_access(shared_plugin_window, desktop):
    window = shared_plugin_window.window
    assert window.workbench_bridge is None
    header = _assistant_header(window)
    assert not any("Codex" in button.text() for button in header.findChildren(QPushButton))
    assert not desktop


@pytest.mark.parametrize("shared_plugin_window", [False], indirect=True)
def test_no_open_project_explains_why_sharing_is_unavailable(shared_plugin_window, desktop):
    dialog = _authorization(shared_plugin_window.window)
    assert "请先打开" in dialog.target.text()
    assert not dialog.launch.isEnabled() and not desktop


@pytest.mark.parametrize(("desktop", "can_propose"), [("development", False), ("edits", True)], indirect=["desktop"])
def test_unconfigured_assistant_opens_read_only_grant_and_window_close_revokes_it(
    shared_plugin_window, desktop, can_propose
):
    window = shared_plugin_window.window
    bridge = window.workbench_bridge
    _until(lambda: not bridge.describe()["error"])
    table = window.workbench.preview.workbench_surface.table
    table.selectRow(0)
    dialog = _authorization(window)
    assert "1 条" in dialog.target.text() and bridge.describe()["source"] in dialog.target.text()
    assert dialog.propose.isVisible() == dialog.history.isVisible() == bridge.edits_enabled == can_propose
    assert dialog.scope.currentData() == "selection" and not desktop

    dialog.launch.click()
    _until(lambda: bool(dialog.command.text()))
    (listener,) = desktop
    grant = listener.grant
    assert grant.scope == "selection" and not (grant.control or grant.references or grant.propose)
    assert tuple(grant.launch) == window.workbench.preview.selected_row_entry_keys()
    assert grant.id in dialog.command.text() and bridge.status == "等待连接"
    assert Path(dialog.directory.text()).is_relative_to(shared_plugin_window.root)
    assert not window.context.dirty
    dialog.revoke.click()
    assert grant.revoked.is_set() and not bridge.active and not dialog.command.text()
    _until(listener.closed.is_set)
    warning = "已撤权，本机凭据清理失败，请检查系统权限。"
    listener.report(warning)
    _until(lambda: warning in dialog.status.text())

    dialog.control.setChecked(True)
    if can_propose:
        dialog.propose.setChecked(True)
    dialog.launch.click()
    _until(lambda: bool(dialog.command.text()))
    first, second = desktop
    first.report(warning)
    first.report("连接失败")
    QTest.qWait(20)
    assert bridge.status == "等待连接"
    assert first.grant.id != second.grant.id and second.grant.id in dialog.command.text()
    assert second.grant.control and second.grant.propose == can_propose
    # Leave this grant active so the desktop fixture can verify revocation at MainWindow.close().
    dialog.close()
    assert bridge.active and not second.grant.revoked.is_set()
