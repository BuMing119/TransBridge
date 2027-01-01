"""Use only synthetic workspace files and a local stand-in for the OS URL handler."""

from pathlib import Path
import subprocess
import sys
from threading import Event
from time import monotonic
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QPushButton
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.coordinators import codex_launch
from transbridge.ui.shell.assistant_navigation import assistant_navigation
from transbridge.ui.tools.smart_assistant import codex_dialog
from transbridge.ui.tools.smart_assistant.panel_header import AssistantPanelHeader


class Bridge(QObject):
    status_changed = pyqtSignal(str)
    status = "已断开"
    active = False
    initial_status = "等待连接"
    edits_enabled = False

    def __init__(self):
        super().__init__()
        self.details = {
            "project_id": "project a",
            "project": "私人正式工程",
            "source": "真实来源",
            "variant": "我的翻译版本",
            "selection_count": "3",
            "binding": "first",
        }
        self.starts = []
        self.reviews = 0
        self.histories = 0

    def describe(self):
        return dict(self.details)

    def start(self, **kwargs):
        self.starts.append(kwargs)
        self.active = True
        self.set_status(self.initial_status)
        return f"{len(self.starts):032x}"

    def set_status(self, value):
        self.status = value
        self.status_changed.emit(value)

    def disconnect(self):
        self.active = False
        self.set_status("已断开")

    def review(self):
        self.reviews += 1

    def history(self):
        self.histories += 1


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "测试 & +#% 移动"
    monkeypatch.setattr(codex_launch, "location_directory", lambda: root)
    return root


@pytest.fixture
def window(layout_app, workspace, monkeypatch):
    urls = []
    monkeypatch.setattr(
        codex_dialog.QDesktopServices, "openUrl", lambda url: urls.append(bytes(url.toEncoded())) or True
    )
    monkeypatch.delenv("TRANSBRIDGE_CODEX", raising=False)
    dialogs = []

    def create(*, edits=False):
        bridge = Bridge()
        bridge.edits_enabled = edits
        dialog = codex_dialog.CodexDialog(bridge)
        dialogs.append(dialog)
        return bridge, dialog, urls

    yield create
    for dialog in dialogs:
        dialog.close()
        dialog.deleteLater()
    settle_layout(layout_app)


def _until(predicate):
    deadline = monotonic() + 5
    while not predicate() and monotonic() < deadline:
        QTest.qWait(10)
    assert predicate()


def test_workspace_is_per_id_without_persistent_launch_or_updated_pointer(workspace):
    a = codex_launch.prepare_launch("../A", "a" * 32)
    b = codex_launch.prepare_launch("../a", "b" * 32)
    assert a.directory != b.directory and a.directory.resolve().is_relative_to(workspace.resolve())
    script = a.directory / "scripts" / "用户.py"
    knowledge = a.directory / "knowledge" / "记录.md"
    guide = a.directory / "guides" / "sdk-1" / "API.md"
    for file in (script, knowledge, guide):
        file.write_text("我写的内容", encoding="utf-8")
    second = codex_launch.prepare_launch("../A", "c" * 32)
    third = codex_launch.prepare_launch("../A", "d" * 32)
    assert second.directory == third.directory == a.directory
    assert "sdk-2" in second.command and "sdk-2" in third.command and "c" * 32 not in third.command
    for file in (script, knowledge, guide):
        assert file.read_text(encoding="utf-8") == "我写的内容"
    for file in workspace.rglob("*"):
        if file.is_file():
            contents = file.read_text(encoding="utf-8")
            assert all(char * 32 not in contents for char in "abcd")


def test_no_model_or_old_chat_can_override_launch_and_wait_state(layout_app, window):
    bridge, dialog, urls = window()
    navigation = assistant_navigation(SimpleNamespace(), lambda: None, open_codex=dialog.present)
    header = AssistantPanelHeader(open_codex=navigation["open_codex"])
    header.set_session_name("其他工程的对话")
    header.resize(480, 44)
    header.show()
    settle_layout(layout_app)
    try:
        assert not header.model_configured
        button = header.findChild(QPushButton)
        assert header.rect().contains(button.geometry())
        QTest.keyClick(button, Qt.Key.Key_Space)
        assert "私人正式工程" in dialog.target.text() and "3 条" in dialog.target.text()
        assert "其他工程" not in dialog.target.text()
        assert not bridge.active and not urls
        assert not dialog.propose.isVisible() and not dialog.history.isVisible()
        dialog.launch.click()
        _until(lambda: urls)
        assert bridge.starts == [dict(scope="selection", control=False, references=False, propose=False)]
        assert "等待连接" in dialog.status.text()
        link = urlsplit(urls[0].decode("ascii"))
        assert (link.scheme, link.netloc, link.path) == ("codex", "threads", "/new")
        params = parse_qs(link.query, strict_parsing=True)
        assert set(params) == {"prompt", "path"}
        directory = Path(params["path"][0])
        assert directory.is_absolute() and directory.is_dir() and "测试 & +#%" in str(directory)
        prompt = params["prompt"][0]
        assert dialog.command.text() in prompt and "-I -m transbridge.sdk --launch " + f"{1:032x}" in prompt
        assert "私人正式工程" not in prompt and "真实来源" not in prompt
        bridge.set_status("正在连接")
        assert "正在连接" in dialog.status.text()
        dialog.close()
        bridge.set_status("已连接")
        dialog.present()
        assert "已连接" in dialog.status.text() and dialog.revoke.isVisible()
        assert len(urls) == 1
        dialog.revoke.click()
        assert "已断开" in dialog.status.text() and not dialog.command.text()
    finally:
        header.close()


def test_disabled_and_changed_binding_require_review_again(window):
    bridge, dialog, urls = window()
    bridge.details["error"] = "请先打开本地工程"
    dialog.present()
    assert not dialog.launch.isEnabled() and "请先打开" in dialog.target.text()
    bridge.details.pop("error")
    dialog.refresh.click()
    dialog.scope.setCurrentIndex(2)
    bridge.details["binding"] = "second"
    dialog.launch.click()
    assert "重新核对" in dialog.notice.text()
    assert dialog.scope.currentData() == "selection"
    assert not bridge.starts and not urls


@pytest.mark.parametrize("ready", [True, False])
def test_ready_workspace_waits_for_the_correct_grant_before_opening(window, ready):
    bridge, dialog, urls = window()
    bridge.initial_status = "正在准备连接"
    dialog.present()
    dialog.launch.click()
    _until(lambda: dialog._worker is None)
    assert not urls and not dialog.command.text()
    if ready:
        bridge.set_status("等待连接")
        assert len(urls) == 1 and dialog.command.text()
        bridge.set_status("等待连接")
        assert len(urls) == 1
    else:
        bridge.active = False
        bridge.set_status("连接失败，请检查本机凭据和管道访问权限。")
        assert not urls and not dialog.command.text()
        assert dialog.launch.isVisible() and "连接失败" in dialog.status.text()


@pytest.mark.parametrize("manual", [True, False])
def test_manual_and_missing_client_offer_explicit_command_without_leaking_permissions(window, monkeypatch, manual):
    monkeypatch.setenv("TRANSBRIDGE_CODEX", "0" if manual else "1")
    bridge, dialog, urls = window(edits=True)
    monkeypatch.setattr(codex_dialog.QDesktopServices, "openUrl", lambda url: urls.append(url) or False)
    dialog.present()
    dialog.scope.setCurrentIndex(1)
    dialog.control.setChecked(True)
    dialog.propose.setChecked(True)
    dialog.launch.click()
    _until(lambda: dialog.command.text())
    assert bool(urls) != manual
    assert ("已关闭自动打开" if manual else "无法打开") in dialog.notice.text()
    assert dialog.directory.text() and bridge.starts == [
        dict(scope="filtered", control=True, references=False, propose=True)
    ]
    dialog.review.click()
    dialog.revoke.click()
    dialog.history.click()
    assert (bridge.reviews, bridge.histories) == (1, 1)
    assert not dialog.propose.isChecked() and not dialog.control.isChecked()


def test_revoking_during_setup_ignores_late_launch(window, monkeypatch):
    bridge, dialog, urls = window()
    release = Event()

    def wait_then_finish(*args):
        release.wait(5)
        return codex_launch.prepare_launch(*args)

    monkeypatch.setattr(codex_dialog, "prepare_launch", wait_then_finish)
    dialog.present()
    dialog.launch.click()
    worker = dialog._worker
    dialog.revoke.click()
    release.set()
    _until(worker.isFinished)
    QTest.qWait(30)
    assert not bridge.active and not urls and not dialog.command.text()


def test_permission_denied_preserves_manual_workbench(window, monkeypatch):
    bridge, dialog, urls = window()

    def deny(**options):
        raise WorkbenchError("UNAVAILABLE", "凭据服务不可用")

    monkeypatch.setattr(bridge, "start", deny)
    dialog.present()
    dialog.launch.click()
    assert "凭据服务不可用" in dialog.notice.text() and dialog.launch.isEnabled()
    assert not bridge.active and not urls


@pytest.mark.integration
def test_isolated_sdk_launcher_passes_only_explicit_binding_and_script_args(workspace):
    workspace.mkdir()
    (workspace / "transbridge.py").write_text("raise AssertionError('shadow')", encoding="utf-8")
    script = workspace / "我的 脚本.py"
    script.write_text(
        "import sys\nfrom transbridge import sdk\nprint(sdk._launch_id, __name__, sys.argv[1:])\n", encoding="utf-8"
    )
    command = [sys.executable, "-I", "-m", "transbridge.sdk"]
    result = subprocess.run(
        [*command, "--launch", "e" * 32, str(script), "--sample"], capture_output=True, cwd=workspace, timeout=10
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == b"e" * 32 + b" __main__ ['--sample']"
    missing = subprocess.run([*command, str(script)], capture_output=True, cwd=workspace, timeout=10)
    assert missing.returncode != 0 and not missing.stdout
