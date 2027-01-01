"""Use real Qt controls, a synthetic directory and a controllable job queue."""

from dataclasses import replace

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QPlainTextEdit, QPushButton
import pytest

from transbridge.application.nexus.catalog import TeamMod, TeamPage
from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError, Selection
from transbridge.application.tasks import TaskCancelled
from transbridge.ui.nexus.my_mods import MyModsPage
from transbridge.ui.nexus.widget import NexusWidget

OWNER = ModPage(10, "301", "同名", "<u>作者</u>", "1", can_publish=True)
MEMBER = ModPage(11, "302", "同名", "原作者", "2")
MAIN = ModFile("301", "102", "汉化")
PATCH = ModFile("301", "103", "汉化")
ORIGINAL = ModFile("302", "104", "原版")
VERSIONS = FileVersion("104", "201", "v2"), FileVersion("104", "202", "v2")


class Directory:
    account = NexusAccount(1, "Alice")
    project = True

    def team(self, page):
        items = (TeamMod(OWNER, "owner"), TeamMod(MEMBER, "contributor")) if page == 1 else ()
        return TeamPage(items, page, 2, 3)

    def lookup(self, page_id, *, verify_owner=True):
        if page_id == 404:
            raise NexusError("页面不可见")
        return OWNER if page_id == OWNER.page_id else MEMBER

    def files(self, mod_id):
        return (MAIN, PATCH) if mod_id == OWNER.mod_id else (ORIGINAL,)

    def versions(self, file_id):
        if file_id == PATCH.file_id:
            raise NexusError("已撤销读取权限")
        return VERSIONS if file_id == ORIGINAL.file_id else (FileVersion(file_id, "200", "en"),)


class Jobs:
    def __init__(self):
        self.pending = []
        self.cancelled = []

    def submit(self, title, work, done, failed):
        self.pending.append((work, done, failed))
        return lambda: self.cancelled.append(title)

    def finish(self, index=0):
        work, done, failed = self.pending.pop(index)
        try:
            value = work(lambda: False, lambda *_: None)
        except NexusError as exc:
            failed(str(exc))
        else:
            done(value)
        QApplication.processEvents()


@pytest.fixture
def browser(own_window):
    directory = Directory()
    jobs = Jobs()
    actions = []
    tabs = own_window(NexusWidget())
    page = MyModsPage(
        tabs,
        jobs=jobs,
        catalog=lambda: directory,
        account=lambda: directory.account,
        on_bind=lambda choice: actions.append(("bind", choice)),
        on_release=lambda choice: actions.append(("release", choice)),
        on_update=lambda choice: actions.append(("update", choice)),
        on_settings=lambda: actions.append(("settings", None)),
        on_package=lambda: actions.append(("package", None)),
        on_open_release=lambda: actions.append(("open", None)),
        has_project=lambda: directory.project,
    )
    tabs.set_page("mods", page)
    tabs.resize(440, 640)
    tabs.show()
    QApplication.processEvents()
    return page, jobs, actions, directory


def _lookup(page, url):
    page._link.setText(url)
    QTest.keyClick(page._link, Qt.Key.Key_Return)


def test_paging_filter_and_keyboard_action_keep_stable_ids(browser):
    page, jobs, actions, _ = browser
    assert not jobs.pending and not page._next.isEnabled()
    assert page._refresh.isVisible() and page._refresh.property("tbSemanticState") == "primary"
    assert not page._reload.isVisible() and not page._mods.isVisible()
    page._refresh.click()
    jobs.finish()
    assert not page._refresh.isVisible() and page._reload.text() == "刷新" and page._reload.isVisible()
    assert page._mods.count() == 2 and not page._previous.isEnabled()
    page._next.click()
    jobs.finish()
    assert "没有 Mod" in page._status.text() and not page._next.isEnabled()
    page._previous.click()
    jobs.finish()
    page._filter.setText("11")
    assert page._mods.item(0).isHidden()
    page._mods.setCurrentRow(1)
    QTest.keyClick(page._mods, Qt.Key.Key_Return)
    jobs.finish()
    assert page.selection == Selection(MEMBER, files=(ORIGINAL,))
    assert not page._bind.isEnabled()
    QTest.keyClick(page._files, Qt.Key.Key_Down)
    jobs.finish()
    assert not page._release.isEnabled()
    assert not page._update.isEnabled()
    page._versions.setCurrentIndex(2)
    assert not actions
    page._bind.click()
    page._update.click()
    expected = Selection(MEMBER, ORIGINAL, VERSIONS, VERSIONS[1], files=(ORIGINAL,))
    assert actions == [("bind", expected), ("update", expected)]


def test_invalid_or_inaccessible_page_and_failed_file_query_preserve_choice(browser):
    page, jobs, actions, _ = browser
    _lookup(page, OWNER.url + "?key=private")
    assert not page._link.text()
    jobs.finish()
    assert page._name.textFormat() == Qt.TextFormat.PlainText
    assert page._release.isEnabled()
    page._files.setCurrentIndex(1)
    jobs.finish()
    original = page.selection
    assert original.file == MAIN and original.files == (MAIN, PATCH)
    for url in (
        "",
        "https://nexusmods.com.evil.example/skyrimspecialedition/mods/11",
        "https://nexusmods.com/game/mods/3",
    ):
        _lookup(page, url)
        assert not jobs.pending and page.selection == original
    _lookup(page, replace(OWNER, page_id=404).url)
    jobs.finish()
    assert "不可见" in page._status.text() and page.selection == original
    page._files.setCurrentIndex(2)
    assert not page._release.isEnabled()
    jobs.finish()
    assert page._files.currentData() == MAIN and "权限" in page._status.text()
    page._release.click()
    page._files.setCurrentIndex(0)
    page._release.click()
    assert actions == [("release", original), ("release", Selection(OWNER, files=(MAIN, PATCH)))]


def test_late_query_cannot_replace_newer_selection_or_other_account(browser):
    page, jobs, actions, directory = browser
    _lookup(page, OWNER.url)
    _lookup(page, MEMBER.url)
    jobs.finish(1)
    jobs.finish()
    assert page.selection.page == MEMBER
    page._files.setCurrentIndex(1)
    page.refresh()
    assert len(jobs.pending) == 1
    page._reload.click()
    directory.account = None
    page.reset()
    jobs.finish()
    jobs.finish()
    assert not page._refresh.isEnabled() and not page._link.isEnabled()
    assert not page._mods.count() and not page._files.count() and page.selection is None
    assert not page._refresh.isVisible() and not page._link.isVisible()
    assert page._connect.isVisible() and not page._detail.isVisible()
    page._connect.click()
    for text in ("制作汉化包", "打开已有汉化包"):
        button = next(b for b in page.findChildren(QPushButton) if b.text() == text)
        assert button.isVisible() and button.isEnabled()
        button.click()
    assert actions == [("settings", None), ("package", None), ("open", None)]
    assert not jobs.pending


def test_click_opens_mod_without_binding_and_numbers_are_available_on_request(browser):
    page, jobs, actions, _ = browser
    page._refresh.click()
    jobs.finish()
    position = page._mods.visualItemRect(page._mods.item(1)).center()
    QTest.mouseClick(page._mods.viewport(), Qt.MouseButton.LeftButton, pos=position)
    assert len(jobs.pending) == 1
    jobs.finish()
    assert page.selection.page == MEMBER and not page._release.isVisible()
    assert not page._versions.isVisible() and not page._bind.isVisible()
    page._files.setCurrentIndex(1)
    jobs.finish()
    assert page._bind.isVisible() and page._bind.text() == "跟踪原版"
    assert page._versions.itemText(1) != page._versions.itemText(2)
    page._versions.setCurrentIndex(2)
    page._numbers.click()
    exposed = page.findChild(QPlainTextEdit)
    assert "文件编号  104" in exposed.toPlainText() and "版本编号  202" in exposed.toPlainText()
    exposed.window().close()
    page._close.click()
    assert page.selection is None and page._shortcuts.isVisible()
    assert not page._detail.isVisible() and page._mods.count() == 2
    assert not actions


def test_narrow_selection_replaces_list_and_escape_restores_the_same_directory(browser):
    page, jobs, actions, _ = browser
    page.window().resize(330, 480)
    page._refresh.click()
    jobs.finish()
    list_bottom = page._mods.mapTo(page, page._mods.rect().bottomLeft()).y()
    assert list_bottom < page._next.mapTo(page, page._next.rect().topLeft()).y()
    page._mods.setCurrentRow(0)
    QTest.keyClick(page._mods, Qt.Key.Key_Return)
    jobs.finish()
    assert page._detail.isVisible() and not page._mods.isVisible()
    page.window().resize(920, 600)
    QApplication.processEvents()
    assert page._detail.isVisible() and page._mods.isVisible()
    assert page._mods.mapTo(page, page._mods.rect().topRight()).x() < page._detail.x()
    page.window().resize(330, 480)
    QApplication.processEvents()
    QTest.keyClick(page, Qt.Key.Key_Escape)
    assert page._mods.isVisible() and page._mods.count() == 2 and not page._detail.isVisible()
    assert not jobs.pending and not actions


def test_escape_cancels_but_hiding_does_not_cancel_or_prevent_results(browser):
    page, jobs, _, _ = browser
    back = []
    page.window().back_requested.connect(lambda: back.append(True))
    _lookup(page, OWNER.url)
    QTest.keyClick(page, Qt.Key.Key_Escape)
    jobs.finish()
    assert page.selection is None and "取消" in page._status.text()
    assert not back
    QTest.keyClick(page, Qt.Key.Key_Escape)
    assert back
    _lookup(page, MEMBER.url)
    page.hide()
    jobs.finish()
    assert len(jobs.cancelled) == 1 and page.selection.page == MEMBER


def test_no_project_allows_only_one_off_publication(browser):
    page, jobs, actions, directory = browser
    directory.project = False
    _lookup(page, OWNER.url)
    jobs.finish()
    assert "打开工程" in page._reason.text()
    assert not page._bind.isEnabled()
    page._release.click()
    assert actions == [("release", Selection(OWNER, files=(MAIN, PATCH)))]


def test_refetch_checks_ownership_and_cancelled_lookup_cannot_restore_old_access(browser):
    page, jobs, _, directory = browser
    _lookup(page, OWNER.url)
    jobs.finish()
    assert page._release.isEnabled()
    directory.lookup = lambda _, **kwargs: replace(OWNER, can_publish=False)
    _lookup(page, OWNER.url)
    jobs.finish()
    assert not page._release.isEnabled()
    directory.lookup = lambda _, **kwargs: OWNER
    _lookup(page, OWNER.url)
    work, _, failed = jobs.pending.pop()
    with pytest.raises(TaskCancelled):
        work(lambda: True, None)
    failed("任务已取消。")
    assert not page._release.isEnabled()


def test_long_remote_labels_do_not_widen_a_narrow_page(browser):
    page, jobs, _, directory = browser
    directory.lookup = lambda _, **kwargs: replace(OWNER, name="LongName" * 50)
    directory.files = lambda _: (replace(MAIN, name="LongName" * 50),)
    page.window().resize(330, 460)
    _lookup(page, OWNER.url)
    jobs.finish()
    page._files.setCurrentIndex(1)
    jobs.finish()
    scroll = page.window().currentWidget()
    assert scroll.horizontalScrollBar().maximum() == 0
    assert page._release.isEnabled()
    for button in page.findChildren(QPushButton):
        if button.isVisible():
            assert button.width() >= button.minimumSizeHint().width()
            scroll.ensureWidgetVisible(button)
            assert scroll.viewport().rect().contains(button.mapTo(scroll.viewport(), button.rect().center()))
