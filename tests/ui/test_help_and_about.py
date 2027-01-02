from __future__ import annotations

import os
from pathlib import Path
import platform
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QDesktopServices, QPalette
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMainWindow, QMessageBox, QPushButton, QTabWidget
import pytest

from transbridge.application.local_logs import runtime
from transbridge.ui.foundation.builtins import DEFAULT_THEME_ID, create_builtin_registry
from transbridge.ui.foundation.model import ThemeScheme
from transbridge.ui.foundation.qt_palette import compile_palette
from transbridge.ui.main_window import MainWindow
from transbridge.ui.shell import about_info, context_help_topics
from transbridge.ui.shell.about_dialog import AboutDialog
from transbridge.ui.shell.action_catalog import DEFAULT_ACTION_CATALOG, IntentId
from transbridge.ui.shell.context_help import DEFAULT_CONTEXT_HELP, ContextHelpController, HelpSection
from transbridge.ui.shell.context_help_qt import ContextHelpPanel
from transbridge.ui.shell.intent_composition import ShellIntentComposition
from transbridge.ui.shell.log_folder import open_log_folder
from transbridge.ui.shell.menu_builder import MenuBuilder

_APP = QApplication.instance() or QApplication([])


def test_help_and_about_data_modules_do_not_import_qt() -> None:
    assert not hasattr(context_help_topics, "QWidget")
    assert not hasattr(about_info, "QDialog")


def test_help_catalog_covers_all_sections_and_has_valid_cross_links() -> None:
    all_topics = DEFAULT_CONTEXT_HELP.all()
    grouped = dict(DEFAULT_CONTEXT_HELP.grouped())

    assert len(all_topics) >= 24
    assert set(HelpSection).issubset(grouped.keys())
    for topic in all_topics:
        assert topic.entry_hint.strip()
        assert topic.steps
        assert topic.notes
        for related_id in topic.related_topics:
            assert DEFAULT_CONTEXT_HELP.get(related_id).topic_id == related_id

    assert DEFAULT_CONTEXT_HELP.search("ESP")[0].topic_id == "plugin"
    assert DEFAULT_CONTEXT_HELP.search("快照")[0].topic_id == "restore-point"
    assert not DEFAULT_CONTEXT_HELP.search("智能助手")
    assert not DEFAULT_CONTEXT_HELP.search("Ctrl+Shift+I")
    assert "智能助手" not in about_info.CAPABILITY_SUMMARY
    codex = DEFAULT_CONTEXT_HELP.search("Codex")[0]
    assert codex.topic_id == "open-in-codex" and "开始页" in codex.entry_hint and "AI 翻译" in codex.entry_hint
    assert any(topic.topic_id == "project-terminology" for topic in DEFAULT_CONTEXT_HELP.search("异译"))


def test_context_help_panel_supports_search_navigation_related_links_and_escape() -> None:
    controller = ContextHelpController(DEFAULT_CONTEXT_HELP)
    panel = ContextHelpPanel(controller)
    panel.resize(960, 620)
    panel.show()
    _APP.processEvents()

    panel.show_topic("plugin", context_identity="project:demo")
    _APP.processEvents()
    assert panel._title.text() == "插件"
    assert panel._steps_section.isVisible()
    assert panel._notes_section.isVisible()
    assert panel._related_section.isVisible()

    # Search filtering narrows list and shows match count, then clearing restores full list.
    panel._search.setText("快照")
    _APP.processEvents()
    assert "条相关主题" in panel._result_hint.text()
    assert not panel._result_hint.text().startswith("找到 0 ")
    listed_ids = [
        panel._topic_list.item(row).data(Qt.ItemDataRole.UserRole) for row in range(panel._topic_list.count())
    ]
    assert "restore-point" in listed_ids

    panel._search.setText("不存在的词条XYZ")
    _APP.processEvents()
    assert "未找到匹配主题" in panel._result_hint.text()

    panel._search.clear()
    _APP.processEvents()
    assert f"共 {len(DEFAULT_CONTEXT_HELP.all())} 项主题" in panel._result_hint.text()

    # Selecting an item from the list updates detail without stealing focus from the list.
    panel._topic_list.setFocus()
    target_row = next(
        row
        for row in range(panel._topic_list.count())
        if panel._topic_list.item(row).data(Qt.ItemDataRole.UserRole) == "source-update"
    )
    panel._topic_list.setCurrentRow(target_row)
    _APP.processEvents()
    assert panel._title.text() == "更新源文件"
    assert panel.focusWidget() is panel._topic_list

    # Clicking a related topic button switches topic and moves focus to title.
    related_buttons = panel._related_section.findChildren(QPushButton)
    restore_button = next(btn for btn in related_buttons if btn.text() == "历史还原点")
    restore_button.click()
    _APP.processEvents()
    assert panel._title.text() == "历史还原点"

    # Esc from search input or topic list emits close_requested without clearing controller directly.
    closes: list[bool] = []
    panel.close_requested.connect(lambda: closes.append(True))
    panel._search.setFocus()
    QTest.keyClick(panel._search, Qt.Key.Key_Escape)
    panel._topic_list.setFocus()
    QTest.keyClick(panel._topic_list, Qt.Key.Key_Escape)
    assert closes == [True, True]
    assert controller.current is not None

    panel.close()


def test_about_info_diagnostic_summary_and_legal_documents() -> None:
    summary = about_info.build_diagnostic_summary(
        "0.2.1.19",
        frozen=False,
        qt_version="6.8.0",
        pyqt_version="6.8.0",
    )

    assert "TransBridge: v0.2.1.19" in summary
    assert "源码运行" in summary
    assert platform.python_version() in summary
    assert "Qt: 6.8.0" in summary
    assert "PyQt6: 6.8.0" in summary
    assert "BuMing119" in about_info.read_legal_document("notice")
    assert "GNU GENERAL PUBLIC LICENSE" in about_info.read_legal_document("license")


def test_about_legal_documents_ignore_an_unfrozen_python_installation(tmp_path, monkeypatch) -> None:
    python_license = tmp_path / "LICENSE.txt"
    python_license.write_text("Python Software Foundation License", encoding="utf-8")
    monkeypatch.setattr(about_info, "sys", SimpleNamespace(executable=str(tmp_path / "python.exe"), _MEIPASS=tmp_path))

    source_root = Path(about_info.__file__).resolve().parents[4]
    assert about_info.resolve_legal_document_path("license") == source_root / "LICENSE"
    assert about_info.resolve_legal_document_path("notice") == source_root / "NOTICE"


@pytest.mark.parametrize("subdirectory", ["licenses", ""], ids=["pep639", "legacy"])
def test_about_legal_documents_read_installed_wheel_metadata(tmp_path, monkeypatch, subdirectory) -> None:
    site_packages = tmp_path / "site-packages"
    metadata = site_packages / "transbridge-1.0.dist-info"
    legal_directory = metadata / subdirectory
    legal_directory.mkdir(parents=True)
    (metadata / "METADATA").write_text("Name: transbridge\nVersion: 1.0\n", encoding="utf-8")
    license_path, notice_path = legal_directory / "LICENSE", legal_directory / "NOTICE"
    license_path.write_text("TransBridge wheel license", encoding="utf-8")
    notice_path.write_text("TransBridge wheel notice", encoding="utf-8")
    (metadata / "RECORD").write_text(
        "".join(f"{path.relative_to(site_packages).as_posix()},,\n" for path in (license_path, notice_path)),
        encoding="utf-8",
    )
    (tmp_path / "LICENSE").write_text("Unrelated install directory license", encoding="utf-8")
    monkeypatch.syspath_prepend(str(site_packages))
    monkeypatch.setattr(about_info, "__file__", str(site_packages / "transbridge/ui/shell/about_info.py"))

    assert about_info.read_legal_document("license") == "TransBridge wheel license"
    assert about_info.read_legal_document("notice") == "TransBridge wheel notice"


def test_about_legal_documents_read_frozen_bundle_and_executable_neighbors(tmp_path, monkeypatch) -> None:
    bundle = tmp_path / "_internal"
    bundle.mkdir()
    (bundle / "NOTICE").write_text("TransBridge bundle notice", encoding="utf-8")
    (tmp_path / "LICENSE.txt").write_text("TransBridge installer license", encoding="utf-8")
    executable = tmp_path / "TransBridge.exe"
    monkeypatch.setattr(about_info, "sys", SimpleNamespace(frozen=True, _MEIPASS=bundle, executable=str(executable)))

    assert about_info.read_legal_document("notice") == "TransBridge bundle notice"
    assert about_info.read_legal_document("license") == "TransBridge installer license"


def test_about_dialog_actions_legal_viewer_and_palette_switch() -> None:
    original_palette = QPalette(_APP.palette())
    registry = create_builtin_registry()
    light = compile_palette(registry.resolve(DEFAULT_THEME_ID, ThemeScheme.LIGHT))
    dark = compile_palette(registry.resolve(DEFAULT_THEME_ID, ThemeScheme.DARK))
    _APP.setPalette(light)

    update_calls: list[bool] = []
    dialog = AboutDialog(version="0.2.1.19", on_check_update=lambda: update_calls.append(True))
    dialog.show()
    _APP.processEvents()

    try:
        assert dialog._version_badge.text() == "v0.2.1.19"
        assert dialog._check_update_button.isVisible()

        dialog._check_update_button.click()
        assert update_calls == [True]

        dialog._copy_info_button.click()
        clipboard = QApplication.clipboard()
        assert clipboard is not None
        assert "TransBridge: v0.2.1.19" in clipboard.text()
        assert dialog._copy_feedback.isVisible()
        assert "已复制" in dialog._copy_feedback.text()

        dialog._legal_button.click()
        _APP.processEvents()
        assert dialog._legal_dialog is not None
        assert dialog._legal_dialog.isVisible()
        tabs = dialog._legal_dialog.findChild(QTabWidget)
        assert tabs is not None
        assert tabs.count() == 2
        for index in range(tabs.count()):
            editor = tabs.widget(index)
            assert editor.property("tbReadOnlyField") is True and editor.isReadOnly()
            editor.selectAll()
            assert editor.textCursor().hasSelection()
        dialog._legal_dialog.close()

        before = dialog.palette().color(QPalette.ColorRole.Window)
        _APP.setPalette(dark)
        _APP.processEvents()
        assert dialog.palette().color(QPalette.ColorRole.Window) != before
    finally:
        dialog.close()
        _APP.setPalette(original_palette)
        _APP.processEvents()


def test_main_window_show_about_reuses_structured_about_dialog() -> None:
    class _HostWindow(QMainWindow):
        show_about = MainWindow.show_about

    calls: list[bool] = []
    window = _HostWindow()
    window._about_dialog = None
    window.update_controller = SimpleNamespace(check_manually=lambda: calls.append(True))

    window.show_about()
    first = window._about_dialog
    assert isinstance(first, AboutDialog)
    assert first.isVisible()

    window.show_about()
    assert window._about_dialog is first

    first._check_update_button.click()
    assert calls == [True]
    first.close()
    window.close()


def test_help_context_action_has_f1_shortcut_and_update_descriptor() -> None:
    help_desc = DEFAULT_ACTION_CATALOG.get(IntentId.HELP_CONTEXT)
    update_desc = DEFAULT_ACTION_CATALOG.get(IntentId.HELP_CHECK_UPDATE)

    assert help_desc.shortcut == "F1"
    assert "快捷键" in help_desc.aliases
    assert update_desc.status_tip


def test_log_folder_opens_only_the_local_root_and_never_overwrites_a_guide(tmp_path, monkeypatch):
    log_root = tmp_path / "log"
    monkeypatch.setattr(runtime, "log_root", lambda: log_root)
    monkeypatch.setattr(runtime, "logging_incomplete", lambda: False)
    calls = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: calls.append(url) or True)
    window = QMainWindow()
    window.context = SimpleNamespace(current_user=None, current_project=None, collection=None)
    for name in (
        "variant_coordinator",
        "tool_windows",
        "project_transfer_coordinator",
        "parse_coordinator",
        "operation_coordinator",
        "update_controller",
        "show_about",
        "show_message",
    ):
        setattr(window, name, Mock())
    composition = ShellIntentComposition(window)
    MenuBuilder(window, composition.menu_callbacks()).build()
    try:
        help_menu = next(action.menu() for action in window.menuBar().actions() if action.text() == "帮助")
        action = next(item for item in help_menu.actions() if item.data() == IntentId.HELP_OPEN_LOG_FOLDER.value)
        assert action.isEnabled()
        help_menu.popup(window.pos())
        help_menu.setActiveAction(action)
        QTest.keyClick(help_menu, Qt.Key.Key_Return)
        guide = log_root / "日志说明.txt"
        text = guide.read_text(encoding="utf-8")
        assert "日志可能包含翻译内容、模型调用和本地文件路径。分享前请确认其中没有不希望公开的信息。" in text
        assert all(word in text for word in ("application", "project", "translation", "export", "14 天", "5 GiB"))
        guide.write_text("mine")
        action.trigger()
        assert guide.read_text() == "mine" and len(calls) == 2
        assert all(url.isLocalFile() and Path(url.toLocalFile()) == log_root for url in calls)
        assert not window.findChildren(QMessageBox)
    finally:
        composition.close()
        window.close()


@pytest.mark.parametrize("failure", ["directory", "shell", "incomplete"])
def test_log_folder_failure_shows_one_selectable_path_and_esc_closes(tmp_path, monkeypatch, failure):
    log_root = tmp_path / "log"
    if failure == "directory":
        log_root.write_text("user file")
    monkeypatch.setattr(runtime, "log_root", lambda: log_root)
    monkeypatch.setattr(runtime, "logging_incomplete", lambda: failure == "incomplete")
    calls = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: calls.append(url) or failure != "shell")
    window = QMainWindow()
    window.resize(450, 320)
    window.show()
    try:
        open_log_folder(window)
        _APP.processEvents()
        (dialog,) = window.findChildren(QMessageBox)
        assert dialog.isVisible() and dialog.informativeText() == str(log_root)
        assert dialog.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByKeyboard
        assert len(calls) == (0 if failure == "directory" else 1)
        if failure == "directory":
            assert log_root.read_text() == "user file"
        if failure == "incomplete":
            assert "部分日志" in dialog.text()
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        assert not dialog.isVisible()
    finally:
        window.close()
