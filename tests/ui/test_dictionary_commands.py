"""Exercise desktop dictionary writes through real workers and project commands."""

from time import monotonic
from types import SimpleNamespace

from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMessageBox
import pytest

from tests.ui.fixtures.current_editing import current_project_factory as project_fixture
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.smart_assistant.tools.types import ToolResult
from transbridge.translation_memory.library import DictionaryLibrary
from transbridge.ui.shell.dictionary_commands import DictionaryCommands

current_project = project_fixture


def wait_for_commands(commands):
    deadline = monotonic() + 5
    while commands.busy and monotonic() < deadline:
        QTest.qWait(5)
    assert not commands.busy


@pytest.fixture
def desktop(current_project, monkeypatch, tmp_path):
    monkeypatch.setattr("transbridge.translation_memory.library.default_library_dir", lambda: tmp_path)
    rows = (
        TranslationEntry("one", "one", "Wait.", "等等。", 1, "INFO:NAM1"),
        TranslationEntry("two", "two", "Stay.", "留下。", 1, "INFO:NAM1"),
    )
    ctx = current_project(rows, esp_path="Follower.esp").context
    popups, refreshed = [], []
    monkeypatch.setattr(QMessageBox, "information", lambda _p, title, text: popups.append(("info", title, text)))
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, title, text: popups.append(("warning", title, text)))
    host = SimpleNamespace(
        context=ctx,
        show_message=lambda _msg: None,
        tool_windows=SimpleNamespace(refresh_open_dictionary=lambda: refreshed.append(True)),
    )
    commands = DictionaryCommands(host)
    yield commands, ctx, rows, popups, refreshed, DictionaryLibrary(tmp_path)
    commands.close()
    wait_for_commands(commands)


def test_desktop_save_and_apply_work_on_current_file(desktop):
    commands, ctx, entries, popups, refreshed, lib = desktop
    commands.save()
    assert commands.busy
    commands.save()
    wait_for_commands(commands)
    assert popups[-1] == ("info", "存入词典", "已将 2 条译文存入个人库。")
    assert refreshed == [True]
    assert sorted(lib.lookup_rows()) == [("Stay.", "留下。", "Follower"), ("Wait.", "等等。", "Follower")]
    commands.save()
    wait_for_commands(commands)
    assert popups[-1][0:2] == ("info", "存入词典")
    assert "没有新增或变更" in popups[-1][2] and refreshed == [True]
    assert ctx.update_projected_entry(entries[0].identity, translation="", stage=0).is_success
    assert ctx.update_projected_entry(entries[1].identity, translation="留在这儿。", stage=1).is_success
    commands.apply()
    wait_for_commands(commands)
    assert popups[-1] == (
        "info",
        "套用词典",
        "已从词典填入 1 条译文：\n"
        "• 精确匹配：1 条（标记为「已翻译」）\n"
        "• 文本匹配：0 条（标记为「有疑问」）\n"
        "• 未命中：0 条",
    )
    restored = ctx.collection.get(entries[0].identity)
    assert (restored.translation, restored.stage) == ("等等。", 1)
    assert ctx.collection.get(entries[1].identity).translation == "留在这儿。"


def test_desktop_command_failure_and_worker_error_show_warning_dialog(desktop):
    commands, _, _, popups, refreshed, _ = desktop
    commands._result(ToolResult.fail("写入服务不可用"))
    assert popups[-1] == ("warning", "翻译词典操作失败", "写入服务不可用")
    assert not refreshed
    commands._error("数据库连接异常")
    assert popups[-1] == ("warning", "翻译词典操作失败", "数据库连接异常")


def test_closing_before_worker_commits_cancels_write(desktop):
    commands, _, _, popups, refreshed, lib = desktop
    commands.save()
    commands.close()
    wait_for_commands(commands)
    assert not list(lib.lookup_rows())
    assert not popups and not refreshed
