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
from PyQt6.QtWidgets import QMessageBox, QPushButton, QWidget
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.coordinators import codex_launch, codex_launcher
from transbridge.ui.i18n import catalog_root, source_template
from transbridge.ui.shell.assistant_navigation import assistant_navigation
from transbridge.ui.tools.smart_assistant.panel_header import AssistantPanelHeader


class Bridge(QObject):
    status_changed = pyqtSignal(str)
    status = "已断开"
    active = False
    initial_status = "等待连接"

    def __init__(self):
        super().__init__()
        self.starts = 0

    def describe(self):
        return {"project_id": "project a", "project": "私人正式工程", "source": "真实来源"}

    def start(self):
        if self.active:
            self.disconnect()
        self.starts += 1
        self.active = True
        self.set_status(self.initial_status)
        return f"{self.starts:032x}"

    def set_status(self, value):
        self.status = value
        self.status_changed.emit(value)

    def disconnect(self):
        self.active = False
        self.set_status("已断开")


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "测试 & +#% 移动"
    root.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(codex_launch, "documents_directory", lambda: root)
    return root


@pytest.fixture
def window(layout_app, workspace, monkeypatch):
    urls = []
    monkeypatch.setattr(
        codex_launcher.QDesktopServices, "openUrl", lambda url: urls.append(bytes(url.toEncoded())) or True
    )
    bridge = Bridge()
    parent = QWidget()
    launcher = codex_launcher.CodexLauncher(bridge, parent)
    yield bridge, launcher, urls
    bridge.disconnect()
    parent.close()
    parent.deleteLater()
    settle_layout(layout_app)


def _until(predicate):
    deadline = monotonic() + 5
    while not predicate() and monotonic() < deadline:
        QTest.qWait(10)
    assert predicate()


@pytest.mark.parametrize(
    ("language", "translation", "opening"),
    [
        ("zh-CN", None, "请连接 TransBridge"),
        ("en-US", None, "Connect to TransBridge"),
        ("en-GB", "Missing the guide path", "Connect to TransBridge"),
        ("ja-JP", "まず {guide} を読んでください。", "まず "),
    ],
)
def test_localized_prompt_keeps_the_same_english_guide_and_command(workspace, language, translation, opening):
    locale = SimpleNamespace(
        snapshot=SimpleNamespace(active_locale=language),
        gettext=lambda source: translation or source,
    )
    args = ("id", "a" * 32, "超越天际")
    default = codex_launch.prepare_launch(*args)
    localized = codex_launch.prepare_launch(*args, codex_launch.prompt_template_for(locale))
    query = parse_qs(urlsplit(localized.url).query, strict_parsing=True)
    assert query["path"] == [str(default.directory)]
    assert localized.command == default.command
    instructions, command = query["prompt"][0].rsplit("\n", 1)
    guide = Path("guides") / "sdk-1" / "API.md"
    assert instructions.startswith(opening)
    assert instructions.count(str(guide)) == 1
    assert "{guide}" not in instructions and "超越天际" not in instructions
    assert command == default.command
    assert (default.directory / guide).read_text(encoding="utf-8").startswith("# TransBridge Workbench SDK")


def test_codex_prompt_is_available_to_ui_translators():
    template = codex_launch.prompt_template_for(None).replace("\n", "\\n")
    for source in (source_template(), catalog_root() / "zh-CN" / "LC_MESSAGES" / "transbridge.po"):
        assert f'msgid "{template}"' in source.read_text(encoding="utf-8")


def test_same_named_projects_keep_separate_reusable_workspaces_without_persisting_launch_ids(workspace):
    a = codex_launch.prepare_launch("../A", "a" * 32, "超越天际")
    b = codex_launch.prepare_launch("../a", "b" * 32, "超越天际")
    assert a.directory == workspace / "TransBridge" / "Codex" / "TransBridge-超越天际"
    assert b.directory.parent == a.directory.parent
    assert b.directory.name == "TransBridge-超越天际 (2)"
    assert codex_launch.prepare_launch("../a", "e" * 32, "超越天际").directory == b.directory
    script = a.directory / "scripts" / "用户.py"
    knowledge = a.directory / "knowledge" / "记录.md"
    guide = a.directory / "guides" / "sdk-1" / "API.md"
    for file in (script, knowledge, guide):
        file.write_text("我写的内容", encoding="utf-8")
    second = codex_launch.prepare_launch("../A", "c" * 32, "超越天际")
    third = codex_launch.prepare_launch("../A", "d" * 32, "超越天际")
    assert second.directory == third.directory == a.directory
    assert "sdk-2" in second.command and "sdk-2" in third.command and "c" * 32 not in third.command
    new_guide = a.directory / "guides" / "sdk-2" / "API.md"
    assert new_guide.read_text(encoding="utf-8").startswith("# TransBridge Workbench SDK")
    for file in (script, knowledge, guide):
        assert file.read_text(encoding="utf-8") == "我写的内容"
    for file in workspace.rglob("*"):
        if file.is_file():
            contents = file.read_text(encoding="utf-8")
            assert all(char * 32 not in contents for char in "abcde")


def test_header_opens_codex_in_one_click_without_a_model_or_chat_data(layout_app, window, workspace):
    bridge, launcher, urls = window
    navigation = assistant_navigation(SimpleNamespace(), lambda: None, open_codex=launcher.open)
    header = AssistantPanelHeader(open_codex=navigation["open_codex"])
    header.set_session_name("其他工程的对话")
    header.resize(480, 44)
    header.show()
    settle_layout(layout_app)
    try:
        assert not header.model_configured
        button = header.findChild(QPushButton)
        assert header.rect().contains(button.geometry())
        assert "全部词条" in button.toolTip()
        QTest.keyClick(button, Qt.Key.Key_Space)
        _until(lambda: urls)
        assert bridge.starts == 1 and not launcher.parent().findChildren(QMessageBox)
        link = urlsplit(urls[0].decode("ascii"))
        assert (link.scheme, link.netloc, link.path) == ("codex", "threads", "/new")
        params = parse_qs(link.query, strict_parsing=True)
        assert set(params) == {"prompt", "path"}
        directory = Path(params["path"][0])
        assert directory == workspace / "TransBridge" / "Codex" / "TransBridge-私人正式工程"
        assert directory.is_absolute() and directory.is_dir()
        prompt = params["prompt"][0]
        assert "-I -m transbridge.sdk --launch " + f"{1:032x}" in prompt
        assert "修改或撤销" in prompt
        assert all(text not in prompt for text in ("私人正式工程", "真实来源", "其他工程的对话"))
        bridge.set_status("正在连接")
        bridge.set_status("已连接")
        assert len(urls) == 1
    finally:
        header.close()


@pytest.mark.parametrize("ready", [True, False])
def test_preparing_coalesces_clicks_and_waits_for_the_listener(window, ready):
    bridge, launcher, urls = window
    bridge.initial_status = "正在准备连接"
    launcher.open()
    launcher.open()
    _until(lambda: launcher._worker is None)
    launcher.open()
    assert not urls and bridge.starts == 1
    if ready:
        bridge.set_status("等待连接")
        bridge.set_status("等待连接")
        assert len(urls) == 1
    else:
        bridge.disconnect()
        bridge.set_status("连接失败，请检查本机凭据和管道访问权限。")
        assert not urls and "连接失败" in launcher.parent().findChild(QMessageBox).text()


def test_missing_client_shows_manual_command_only_until_disconnect(window, workspace, monkeypatch):
    bridge, launcher, urls = window
    monkeypatch.setattr(codex_launcher.QDesktopServices, "openUrl", lambda url: urls.append(url) or False)
    launcher.open()
    _until(lambda: urls)
    box = launcher.parent().findChild(QMessageBox)
    assert box.isVisible() and "无法打开" in box.text()
    assert f"--launch {1:032x}" in box.text()
    assert str(workspace / "TransBridge" / "Codex" / "TransBridge-私人正式工程") in box.text()
    bridge.disconnect()
    assert not box.isVisible()


def test_revoking_during_setup_ignores_late_launch(window, monkeypatch):
    bridge, launcher, urls = window
    release = Event()

    def wait_then_finish(*args):
        release.wait(5)
        return codex_launch.prepare_launch(*args)

    monkeypatch.setattr(codex_launcher, "prepare_launch", wait_then_finish)
    launcher.open()
    worker = launcher._worker
    bridge.disconnect()
    release.set()
    _until(worker.isFinished)
    QTest.qWait(30)
    assert not bridge.active and not urls


def test_preparation_failure_revokes_session_and_allows_retry(window, monkeypatch):
    bridge, launcher, urls = window

    def fail(*args):
        raise ValueError("工作区目录不可用。")

    monkeypatch.setattr(codex_launcher, "prepare_launch", fail)
    launcher.open()
    _until(lambda: launcher.parent().findChild(QMessageBox))
    assert "工作区目录不可用" in launcher.parent().findChild(QMessageBox).text()
    assert not bridge.active and not urls
    monkeypatch.setattr(codex_launcher, "prepare_launch", codex_launch.prepare_launch)
    launcher.open()
    _until(lambda: urls)
    assert bridge.active and bridge.starts == 2


def test_permission_denied_preserves_manual_workbench(window, monkeypatch):
    bridge, launcher, urls = window

    def deny():
        raise WorkbenchError("UNAVAILABLE", "凭据服务不可用")

    monkeypatch.setattr(bridge, "start", deny)
    launcher.open()
    assert "凭据服务不可用" in launcher.parent().findChild(QMessageBox).text()
    assert not bridge.active and not urls


@pytest.mark.integration
def test_isolated_sdk_launcher_passes_only_explicit_binding_and_script_args(workspace):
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
