import os

from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PyQt6.QtGui import QDragEnterEvent, QDropEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QPushButton
import pytest

from tests.plugin_fixtures import write_plugin
from tests.ui.responsive_layout_support import themed_layout_app as themed_layout_app
from tests.ui.test_file_desk_integration import desk_window as desk_window
from transbridge.ui.coordinators.codex_launcher import CodexLauncher
from transbridge.ui.shell.start_creation_panel import StartCreationPanel


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop launcher")
@pytest.mark.parametrize("desk_window", ["standard"], indirect=True)
@pytest.mark.usefixtures("desk_window")
def test_one_visible_codex_action_uses_the_same_launcher_across_pages(request, monkeypatch):
    window = request.getfixturevalue("desk_window")
    launches = []
    monkeypatch.setattr(CodexLauncher, "open", lambda launcher: launches.append(launcher))
    assert not window.context.active_project_id
    for page in (window.start_center, window.workbench, window.start_center):
        window.mode_tabs.setCurrentWidget(page)
        QApplication.processEvents()
        (button,) = [
            item for item in window.findChildren(QPushButton) if item.text() == "在 Codex 中打开" and item.isVisible()
        ]
        assert page.isAncestorOf(button) and button.isEnabled()
        button.setFocus()
        QTest.keyClick(button, Qt.Key.Key_Space)
    assert len(launches) == 3 and all(launcher is launches[0] for launcher in launches)
    assert launches[0].parent() is window
    assert not hasattr(window.tool_windows, "assistant_panel")


@pytest.mark.parametrize("desk_window", ["standard"], indirect=True)
@pytest.mark.usefixtures("desk_window")
def test_plugin_drop_zone_honours_availability_and_opens_reviewed_source(request, tmp_path):
    window = request.getfixturevalue("desk_window")
    panel = window.start_center.findChild(StartCreationPanel)
    target = panel.drop_button
    assert target.isVisible() and target.acceptDrops()
    source = write_plugin(tmp_path / "Companion.esp", [(0x800, "Npc", "Welcome.")])
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(source))])
    args = (Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)

    window.start_center.set_creation_available(False, "建项服务不可用")
    enter = QDragEnterEvent(QPoint(2, 2), *args)
    QApplication.sendEvent(target, enter)
    assert not enter.isAccepted()
    assert not target.isEnabled() and target.toolTip() == "建项服务不可用"

    window.start_center.set_creation_available(True)
    enter = QDragEnterEvent(QPoint(2, 2), *args)
    QApplication.sendEvent(target, enter)
    assert enter.isAccepted()
    drop = QDropEvent(QPointF(2, 2), *args)
    QApplication.sendEvent(target, drop)
    assert drop.isAccepted()
    assert window.start_center._pages.currentWidget() is window.start_center._draft_page
    assert window.start_center._source_list.item(0).toolTip() == str(source)


def test_new_project_cards_and_drop_zone_activate_from_keyboard(layout_app):
    panel = StartCreationPanel()
    panel.resize(264, 540)
    panel.show()
    try:
        empty = panel.empty_button
        assert empty.findChild(QLabel, "startCreationDetail") is None
        assert panel.new_from_file.findChild(QLabel, "startCreationDetail") is not None
        title = empty.findChild(QLabel, "startCreationTitle")
        assert abs(title.geometry().center().y() - empty.rect().center().y()) <= 1
        assert empty.toolTip() == "创建空工程，稍后添加翻译文件"
        panel.set_creation_available(False, "建项服务不可用")
        assert empty.toolTip() == "建项服务不可用"
        panel.set_creation_available(True)
        assert empty.toolTip() == "创建空工程，稍后添加翻译文件"
        requests = []
        panel.choose_plugin_requested.connect(lambda: requests.append("plugin"))
        panel.create_empty_requested.connect(lambda: requests.append("empty"))
        for button in (panel.new_from_file, panel.empty_button, panel.drop_button):
            button.setFocus()
            QTest.keyClick(button, Qt.Key.Key_Space)
        assert requests == ["plugin", "empty", "plugin"]
        assert panel.new_from_file.geometry().bottom() < panel.empty_button.y()
        assert panel.empty_button.geometry().bottom() < panel.drop_button.y()
    finally:
        panel.close()
