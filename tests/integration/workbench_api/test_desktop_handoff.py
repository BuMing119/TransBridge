# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Opt-in local Codex deep link test. Never send or accept anything on the user's behalf."""

import os
import re
from urllib.parse import parse_qs, urlsplit

from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QApplication, QPushButton
import pytest

from tests.integration.workbench_api.test_desktop_connection import (
    _require_logon_credentials,
    _retired,
    _run_in_process,
)
from tests.integration.workbench_api.test_workbench_scripts import run_script
from tests.ui.test_project_creation_reuse import _until, shared_plugin_window as window_fixture
from transbridge.config.llm import LLMConfig
from transbridge.ui.coordinators import codex_launch

shared_plugin_window = window_fixture
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.name != "nt" or os.getenv("TRANSBRIDGE_CODEX_DESKTOP_SMOKE") != "1",
        reason="Opens an unsent Codex draft on the local Windows desktop",
    ),
]


@pytest.fixture(autouse=True)
def desktop_paths(tmp_path, monkeypatch):
    _require_logon_credentials()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(codex_launch, "documents_directory", lambda: tmp_path / "Documents")
    monkeypatch.setattr("transbridge.config.paths.default_data_path", lambda: tmp_path / "settings")
    monkeypatch.setattr(LLMConfig, "load_from_file", lambda *args, **kwargs: LLMConfig())


@pytest.mark.parametrize("shared_plugin_window", [True, False], indirect=True, ids=["project", "empty-window"])
def test_native_codex_handoff_and_independent_check_script(shared_plugin_window, monkeypatch):
    window = shared_plugin_window.window
    bridge = window.workbench_bridge
    _until(lambda: not bridge.describe()["error"])
    open_url = QDesktopServices.openUrl
    receipts = []

    def observe(url):
        accepted = open_url(url)
        receipts.append((url, accepted))
        return accepted

    monkeypatch.setattr(QDesktopServices, "openUrl", observe)
    assert window.tool_windows.assistant_panel is None
    empty = shared_plugin_window.original_project_id is None
    button = window.findChild(QPushButton, "startOpenInCodex" if empty else "openInCodex")
    _until(button.isVisible)
    button.click()
    _until(lambda: bool(receipts))
    ((url, accepted),) = receipts
    assert accepted, "Windows rejected the Codex deep link."
    query = parse_qs(urlsplit(bytes(url.toEncoded()).decode("ascii")).query, strict_parsing=True)
    workspace = shared_plugin_window.root / "Documents/TransBridge/Codex/TransBridge 工作台"
    assert query["path"] == [str(workspace)]
    launch = re.search(r"--launch ([0-9a-f]{32})", query["prompt"][0])[1]
    script = workspace / "guides/sdk-1/check.py"
    window.showMinimized()
    result = run_script(QApplication.instance(), _run_in_process, script, launch)
    assert result["project_id"] == shared_plugin_window.original_project_id
    if empty:
        assert result["variant_id"] is result["source_id"] is None
        assert result["selected_count"] == 0
    else:
        assert result["source_id"] == window.context.active_slot.source_id
    assert window.tool_windows.assistant_panel is None
    bridge.disconnect()
    _until(lambda: _retired(launch))
