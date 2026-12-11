"""The start-page directory searches real rows and retains the native opening flow."""

from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtTest import QTest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from transbridge.ui.shell.start_center import RecentProjectViewState
from transbridge.ui.shell.start_center_projects import StartCenterProjectsPanel


def test_replacing_project_dialog_before_deferred_deletion_keeps_the_new_dialog(layout_app):
    panel = StartCenterProjectsPanel()
    panel.render((RecentProjectViewState("a", "城镇", "/a", True),), current=True)
    item = panel.project_list.item(0)
    try:
        panel.project_list.project_invoked.emit(item)
        first = panel._project_dialog
        panel.project_list.project_invoked.emit(item)
        current = panel._project_dialog
        assert current is not None and current is not first
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert panel._project_dialog is current
        current.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert panel._project_dialog is None
    finally:
        panel.close()
        panel.deleteLater()


def test_search_matches_source_or_name_and_opens_filtered_project(layout_app):
    panel = StartCenterProjectsPanel()
    a = RecentProjectViewState(
        "a",
        "城镇",
        "/a",
        True,
        source_name="Riverwood.esm 等 2 个文件",
        sources=(("riverwood", "Riverwood.esm"), ("whiterun", "Whiterun.esp")),
        total=12,
        translated=3,
    )
    b = RecentProjectViewState("b", "旧译本", "/b", True)
    panel.render((a, b), current=True)
    panel.resize(620, 320)
    panel.show()
    try:
        settle_layout(layout_app)
        assert panel.count_badge.text() == "2"
        assert panel.project_list.visualItemRect(panel.project_list.item(1)).height() >= 64
        panel.search.setText("  ERWOOD  ")
        only = panel.project_list.item(0)
        assert panel.count_badge.text() == "1"
        assert only.text() == "城镇"
        assert "已翻译 25%" in only.data(Qt.ItemDataRole.AccessibleTextRole)
        panel.search.setText("  RUN.ESP  ")
        assert panel.project_list.count() == 1
        assert panel.project_list.item(0).text() == "城镇"
        # A background directory refresh keeps the current query.
        panel.render((b, a), current=True)
        assert panel.project_list.count() == 1
        panel.project_list.setCurrentRow(0)
        opened = []
        panel.open_current_requested.connect(opened.append)
        QTest.keyClick(panel.project_list, Qt.Key.Key_Return)
        panel._project_dialog.current_window_button.click()
        assert opened == ["/a"]
        panel.search.setText("旧译本")
        assert panel.project_list.item(0).data(Qt.ItemDataRole.AccessibleTextRole) == "旧译本，可打开"
        panel.search.setText("no match")
        assert panel.projects_empty.text() == "没有匹配的工程"
        assert panel.count_badge.text() == "0" and panel.project_list.isHidden()
        panel.search.clear()
        assert panel.project_list.count() == 2 and panel.projects_empty.isHidden()
    finally:
        panel.close()
        panel.deleteLater()
