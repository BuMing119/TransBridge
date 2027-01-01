from types import SimpleNamespace
from unittest.mock import Mock, call
from zipfile import ZipFile

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QLineEdit, QMainWindow, QPushButton, QScrollArea, QWidget

from tests.ui.test_file_desk_integration import _mode, desk_window as desk_window
from tests.ui.test_project_creation_reuse import _until
from transbridge.ui.nexus import NexusWidget
from transbridge.ui.nexus.history import HistoryPage
from transbridge.ui.nexus.my_mods import MyModsPage
from transbridge.ui.nexus.release_dialog import ReleasePage
from transbridge.ui.nexus.translations import TranslationsPage
from transbridge.ui.shell.action_catalog import IntentId
from transbridge.ui.shell.intent_composition import ShellIntentComposition
from transbridge.ui.shell.menu_builder import MenuBuilder
from transbridge.ui.shell.navigation_rail import WorkspaceShell


def test_menu_and_project_actions_route_by_intent_without_paratranz(own_window):
    window = own_window(QMainWindow())
    host = Mock(context=SimpleNamespace(project_name=""))
    composition = ShellIntentComposition(host)
    handles = MenuBuilder(window, composition.menu_callbacks()).build()
    menu = next(action.menu() for action in window.menuBar().actions() if action.text() == "Nexus Mods")
    actions = {action.data(): action for action in menu.actions() if not action.isSeparator()}
    try:
        menu.aboutToShow.emit()
        for intent in (IntentId.NEXUS_BIND, IntentId.NEXUS_CHECK, IntentId.NEXUS_SOURCE_UPDATE):
            assert not actions[intent].isEnabled()
            assert "请先打开" in actions[intent].toolTip()
            assert not composition.dispatch(intent).accepted
        for intent in (
            IntentId.NEXUS_MODS,
            IntentId.NEXUS_RELEASE,
            IntentId.NEXUS_HISTORY,
            IntentId.NEXUS_TRANSLATIONS,
        ):
            actions[intent].trigger()
        assert host.show_nexus.call_args_list == [call("mods"), call("release"), call("history"), call("translations")]
        actions[IntentId.SETTINGS_NEXUS].trigger()
        host.tool_windows.show_nexus_settings.assert_called_once_with()
        actions[IntentId.NEXUS_PACKAGE].trigger()
        host.context.project_name = "工程"
        handles.workbench_nexus.aboutToShow.emit()
        for action in handles.workbench_nexus.actions():
            assert action is actions[action.data()] and action.isEnabled()
            action.trigger()
        assert host.nexus_coordinator.mock_calls == [
            call.package(),
            call.bind_project(),
            call.check_project(),
            call.update_source(),
            call.package(),
        ]
        assert host.show_nexus.call_args_list[-1] == call("release")
        assert not host.operation_coordinator.mock_calls
    finally:
        composition.close()


def test_nexus_tabs_preserve_draft_across_modes_and_allow_keyboard_return(own_window):
    shell = own_window(WorkspaceShell())
    for label in ("工作台", "ParaTranz", "开始"):
        shell.addTab(QWidget(), label)
    widget = NexusWidget()
    shell.addTab(widget, "Nexus Mods")
    draft = QLineEdit("未提交草稿")
    draft.setMinimumWidth(720)
    widget.set_page("release", draft)
    shown = []
    widget.page_changed.connect(shown.append)
    widget.back_requested.connect(lambda: shell.setCurrentIndex(0))
    shell.resize(520, 460)
    shell.show()
    widget.show_page("release")
    assert not shown
    shell.navigation._page_buttons[3].click()
    QApplication.processEvents()
    area = widget.currentWidget()
    assert isinstance(area, QScrollArea) and area.horizontalScrollBar().isVisible()
    assert shown == ["release"] and draft.isVisible()
    assert [widget.tabText(index) for index in range(widget.count())] == [
        "我的 Mod",
        "发布中心",
        "发布记录",
        "汉化管理",
    ]
    QTest.keyClick(widget.tabBar(), Qt.Key.Key_Right)
    assert shown == ["release", "history"]
    shell.show_simple_page(QWidget())
    shell.restore_standard_page()
    assert shown == ["release", "history", "history"]
    widget.show_page("release")
    assert draft.isVisible() and draft.text() == "未提交草稿"
    QTest.keyClick(widget.tabBar(), Qt.Key.Key_Escape)
    assert shell.currentIndex() == 0


def test_offline_navigation_from_simple_mode_keeps_the_release_draft(request):
    window = request.getfixturevalue("desk_window")
    assert not window.mode_tabs.navigation.isVisible()
    assert not window.nexus_widget.findChildren(ReleasePage)
    assert window.dispatch_intent(IntentId.NEXUS_RELEASE).accepted
    QApplication.processEvents()
    assert window.central_stack.currentWidget() is window.nexus_widget
    assert window.mode_tabs.navigation.isVisible()
    page = window.nexus_widget.currentWidget().widget()
    assert isinstance(page, ReleasePage)
    draft = next(field for field in page.findChildren(QLineEdit) if field.accessibleName() == "显示名称（英文）")
    draft.setText("离线成品")
    _mode(window, "Simple").click()
    _mode(window, "Standard").click()
    assert draft.isVisible() and draft.text() == "离线成品"
    for key, page_type in (("mods", MyModsPage), ("history", HistoryPage), ("translations", TranslationsPage)):
        window.show_nexus(key)
        current = window.nexus_widget.currentWidget().widget()
        assert isinstance(current, page_type) and current.isVisible()
    _until(lambda: current.stop.isHidden())
    assert not current.check_all.isEnabled()
    window.show_nexus("release")
    assert draft.isVisible() and draft.text() == "离线成品"
    QTest.keyClick(draft, Qt.Key.Key_Escape)
    assert window.central_stack.currentWidget() is window.start_center
    assert window.context.active_project_id is None


def test_offline_package_shortcut_inspects_the_chosen_file_without_an_account(request, tmp_path, monkeypatch):
    window = request.getfixturevalue("desk_window")
    archive = tmp_path / "霜月城汉化.zip"
    with ZipFile(archive, "w") as data:
        data.writestr("Moon.esp", b"fixture")
    choose = Mock(return_value=(str(archive), ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", choose)
    window.show_nexus("mods")
    tabs = window.nexus_widget
    mods = tabs.currentWidget().widget()
    next(button for button in mods.findChildren(QPushButton) if button.text() == "打开已有汉化包").click()
    choose.assert_called_once()
    assert tabs.current_page == "release"
    page = tabs.currentWidget().widget()
    _until(lambda: page._inputs.archive_name.text() == archive.name)
    assert page._inputs.connect_account.isVisible()
    assert page._inputs.archive_badge.text() == "已检查"
    assert not page._review.isVisible()
    assert window.context.active_project_id is None
