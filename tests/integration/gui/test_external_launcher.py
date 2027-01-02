# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Open Codex directly from the workbench on Windows, with no assistant loaded."""

import os
from pathlib import Path
import sys
from threading import Event, current_thread
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QPushButton
import pytest

from tests.ui.test_project_creation_reuse import _until, shared_plugin_window as window_fixture
from transbridge.config.llm import LLMConfig
from transbridge.ui.coordinators import agent_setup, agent_workspace, codex_launch

shared_plugin_window = window_fixture
pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows desktop launcher")]


@pytest.fixture(autouse=True)
def desktop(tmp_path, monkeypatch, request):
    """Isolate all local state before the synthetic project and real window are created."""
    installed = getattr(request, "param", "source") == "installed"
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    documents = tmp_path / "我的文档"
    documents.mkdir()
    monkeypatch.setattr(agent_workspace, "documents_directory", lambda: documents)
    monkeypatch.setattr("transbridge.config.paths.default_data_path", lambda: tmp_path / "settings")
    monkeypatch.setattr(LLMConfig, "load_from_file", lambda *args, **kwargs: LLMConfig())
    if installed:
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        runtime = tmp_path / "安装目录" / "_internal" / "automation" / "python.exe"
        runtime.parent.mkdir(parents=True)
        runtime.touch()
        executable = tmp_path / "安装目录" / "TransBridge.exe"
        monkeypatch.setattr(agent_setup, "sys", SimpleNamespace(frozen=True, executable=str(executable)))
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
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: urls.append(url) or True)
    yield SimpleNamespace(listeners=listeners, urls=urls, documents=documents)
    # shared_plugin_window has now closed its real MainWindow, even if a grant was still active.
    for listener in listeners:
        assert listener.grant.revoked.is_set()
        assert listener.closed.wait(3)
    assert len(urls) == len(listeners)


def _codex_button(window):
    assert not hasattr(window.tool_windows, "assistant_panel")
    (button,) = window.workbench.findChildren(QPushButton, "openInCodex")
    assert button.isEnabled() and button.focusPolicy() & Qt.FocusPolicy.TabFocus
    return button


def _dialogs():
    return {widget for widget in QApplication.topLevelWidgets() if isinstance(widget, QDialog) and widget.isVisible()}


def _handoff(url):
    parts = urlsplit(bytes(url.toEncoded()).decode("ascii"))
    assert (parts.scheme, parts.netloc, parts.path) == ("codex", "threads", "/new")
    query = parse_qs(parts.query, strict_parsing=True)
    assert set(query) == {"path", "prompt"}
    return Path(query["path"][0]), query["prompt"][0]


@pytest.mark.parametrize("shared_plugin_window", [False], indirect=True)
def test_start_page_launches_a_window_without_selecting_any_project(shared_plugin_window, desktop):
    window = shared_plugin_window.window
    button = window.start_center.findChild(QPushButton, "startOpenInCodex")
    _until(button.isVisible)
    assert button.isEnabled() and button.focusPolicy() & Qt.FocusPolicy.TabFocus
    assert not _codex_button(window).isVisible()
    before = _dialogs()
    button.setFocus()
    QTest.keyClick(button, Qt.Key.Key_Space)
    _until(lambda: bool(desktop.urls))
    assert _dialogs() == before and not hasattr(window.tool_windows, "assistant_panel")
    assert window.workbench_bridge.active and not window.context.active_project_id
    (listener,) = desktop.listeners
    directory, prompt = _handoff(desktop.urls[0])
    assert f"--launch {listener.grant.id}" in prompt
    assert "未打开工程" in prompt and "knowledge" not in prompt
    assert not (directory / "knowledge").exists()


def test_codex_button_uses_ui_catalog_instead_of_translation_target(shared_plugin_window, desktop, monkeypatch):
    window = shared_plugin_window.window
    _until(lambda: not window.workbench_bridge.describe()["error"])
    monkeypatch.setattr(LLMConfig, "load_from_file", lambda *args, **kwargs: LLMConfig(target_lang="ja_JP"))
    button = _codex_button(window)
    lookups = []

    def gettext(message):
        lookups.append((current_thread(), message))
        return "Lisez {guide} avant de vous connecter à TransBridge.\n{project} {variant} {source} {knowledge}"

    locale = SimpleNamespace(snapshot=SimpleNamespace(active_locale="fr-FR"), gettext=gettext)
    with monkeypatch.context() as patch:
        patch.setattr(window, "ui_foundation", SimpleNamespace(locale=locale))
        button.click()
        _until(lambda: bool(desktop.urls))

    assert (current_thread(), codex_launch.prompt_template_for(None)) in lookups
    directory, prompt = _handoff(desktop.urls[0])
    guide = Path("guides") / "sdk-1" / "API.md"
    assert (directory / guide).is_file()
    assert prompt.startswith(f"Lisez {guide} avant de vous connecter à TransBridge.\n")
    assert f"--launch {desktop.listeners[0].grant.id}" in prompt


@pytest.mark.parametrize("desktop", ["source", "installed"], indirect=True)
def test_one_key_opens_codex_without_dialog_and_reopening_replaces_session(shared_plugin_window, desktop):
    window = shared_plugin_window.window
    bridge = window.workbench_bridge
    _until(lambda: not bridge.describe()["error"])
    table = window.workbench.preview.workbench_surface.table
    if getattr(sys, "frozen", False):
        table.selectRow(0)
    else:
        table.clearSelection()
    button = _codex_button(window)
    assert button.isVisible()
    before = _dialogs()
    assert not bridge.active and not desktop.listeners and not desktop.urls

    button.setFocus()
    QTest.keyClick(button, Qt.Key.Key_Space)
    _until(lambda: bool(desktop.urls))
    (first,) = desktop.listeners
    directory, prompt = _handoff(desktop.urls[0])
    assert _dialogs() == before
    assert tuple(first.grant.launch) == window.workbench.preview.selected_row_entry_keys()
    assert bridge.active and bridge.status == "等待连接"
    assert directory == desktop.documents / "TransBridge" / "Codex" / "TransBridge 工作台"
    assert directory.is_dir()
    assert not hasattr(window.tool_windows, "assistant_panel")
    assert all(bridge.describe()[field] in prompt for field in ("project", "variant", "source"))
    assert f"--launch {first.grant.id}" in prompt
    assert "Project A translation" not in prompt and "Original" not in prompt
    if getattr(sys, "frozen", False):
        assert str(shared_plugin_window.root / "安装目录" / "_internal" / "automation" / "python.exe") in prompt
    assert not window.context.dirty

    button.click()
    _until(lambda: len(desktop.urls) == 2)
    _, second = desktop.listeners
    _until(first.closed.is_set)
    assert first.grant.revoked.is_set()
    reopened, new_prompt = _handoff(desktop.urls[1])
    assert reopened == directory
    assert f"--launch {second.grant.id}" in new_prompt and first.grant.id not in new_prompt
    first.report("已撤权，本机凭据清理失败，请检查系统权限。")
    first.report("连接失败")
    QTest.qWait(20)
    assert bridge.status == "等待连接"
    assert _dialogs() == before
    # Leave this session active so the desktop fixture can verify automatic cleanup at MainWindow.close().
    assert bridge.active and not second.grant.revoked.is_set()
