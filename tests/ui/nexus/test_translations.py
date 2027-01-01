"""Offline management UI tests with explicit, reorderable task completions."""

from dataclasses import replace
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel
import pytest

from transbridge.application.nexus.catalog import Changelog
from transbridge.application.nexus.checks import CheckResult, CheckRow
from transbridge.application.nexus.contracts import FileVersion, NexusAccount, NexusError
from transbridge.application.projects.nexus_binding import NexusTarget, NexusTrack
from transbridge.ui.nexus.changelog_dialog import ChangelogDialog
from transbridge.ui.nexus.translations import TranslationsPage

_APP = QApplication.instance() or QApplication([])


def _row(project="one", source="Mod", page=11, file="main", version="new") -> CheckRow:
    return CheckRow(
        project_id=project,
        project_name="同名工程",
        variant_id="translation",
        source_ids=(source,),
        source_names=(source + ".esp",),
        track=NexusTrack(page, "original", file, (source,)),
        target=NexusTarget(page + 1, "localised", "upload", 6, (source,)),
        latest=FileVersion(file, version, "1.7.3"),
        adapted_version="1.7.2",
        published_version="1.7.2-r2",
        checked_at=1700000000,
        update_status="有更新",
        release_status="待发布",
        reason="已核实",
        error="",
    )


class _Jobs:
    def __init__(self):
        self.pending = []

    def submit(self, title, work, done, failed):
        task = SimpleNamespace(work=work, done=done, failed=failed, stopped=False)
        self.pending.append(task)
        return lambda: setattr(task, "stopped", True)

    def deliver(self, index=0):
        task = self.pending.pop(index)
        try:
            result = task.work(lambda: task.stopped, lambda *_: None)
        except NexusError as exc:
            task.failed(str(exc))
        else:
            task.done(result)


@pytest.fixture
def view():
    jobs = _Jobs()
    state = SimpleNamespace(
        account=NexusAccount(6, "Tester"),
        rows=(_row(),),
        requests=[],
        errors=(),
        logs=(),
        read_mods=[],
        opened=[],
        released=[],
        browsed=[],
        settings=[],
        updated=[],
        notices=[],
    )

    def run(*, project_id, file_id, refresh, cancelled, progress):
        state.requests.append((project_id, file_id, refresh))
        progress(1, 1)
        return CheckResult(rows=state.rows, errors=state.errors, cancelled=cancelled())

    def changelogs(mod_id):
        state.read_mods.append(mod_id)
        if isinstance(state.logs, NexusError):
            raise state.logs
        return state.logs

    page = TranslationsPage(
        None,
        jobs=jobs,
        account=lambda: state.account,
        checks=lambda: SimpleNamespace(run=run),
        catalog=lambda: SimpleNamespace(changelogs=changelogs),
        on_open=state.opened.append,
        on_update=state.updated.append,
        on_release=state.released.append,
        on_browse=lambda: state.browsed.append(True),
        on_settings=lambda: state.settings.append(True),
        notify=state.notices.append,
    )
    page.resize(330, 670)
    page.show()
    _APP.processEvents()
    yield page, state, jobs
    page.reset()
    page.close()
    page.deleteLater()


def _command(item, title):
    if title == item.main.text():
        item.main.click()
        return
    next(action for action in item.menu.actions() if action.text() == title).trigger()


def _labels(parent):
    return [label.text() for label in parent.findChildren(QLabel) if label.isVisibleTo(parent)]


def test_cache_first_summary_filter_sort_and_keyboard_navigation(view, monkeypatch):
    page, state, jobs = view
    target = _row("two", "Actors", page=41)
    state.rows = (_row(), _row(source="Voice"), _row(source="Maps"), target)
    page.refresh()
    assert page.panel.isHidden() and not page.check_all.isEnabled()
    jobs.deliver()
    assert state.requests == [(None, None, False)]
    assert not state.notices
    assert page.counts[""].text().endswith("2")
    page.search.setText("actors")
    page.counts["待发布"].click()
    assert len(page.items) == 1
    assert page.items[0].row == target
    page.search.clear()
    page.order.setCurrentText("按文件名")
    item = page.items[0]
    assert item.row == target
    assert item.title.full_text == "同名工程 · #42"
    assert "原版 1.7.2 → 1.7.3" in item.versions.full_text and "汉化 1.7.2-r2" in item.versions.full_text
    _command(item, "打开工程")
    _command(item, "发布预览")
    _APP.processEvents()
    item.main.setFocus()
    QTest.keyClick(item.main, Qt.Key.Key_Return)
    assert state.opened == ["two"] and state.released == ["two"]
    assert state.updated == [target]
    urls = []
    monkeypatch.setattr(
        "transbridge.ui.nexus.changelog_dialog.QDesktopServices.openUrl",
        lambda url: urls.append(url.toString()) or True,
    )
    _command(item, "原版页面")
    _command(item, "汉化页面")
    assert urls == [f"https://www.nexusmods.com/skyrimspecialedition/mods/{n}" for n in (41, 42)]
    page.status.setCurrentText("已同步")
    assert not page.items and not page.no_match.isHidden()
    item.main.click()
    assert state.updated == [target]
    assert not jobs.pending


def test_filter_counts_only_verified_projects_and_preserves_pagination(view):
    page, state, jobs = view
    published = replace(_row(), release_status="已同步", update_status="已适配")
    waiting = replace(_row("next"), update_status="已适配")
    state.rows = (published, waiting, *(_row("third", f"source-{i}") for i in range(10)))
    page.refresh()
    jobs.deliver()
    assert [button.text().split()[-1] for button in page.counts.values()] == ["3", "1", "2"]
    assert len(page.items) == 10 and page.next.isEnabled()
    page.next.click()
    assert len(page.items) == 2 and page.prev.isEnabled()
    page.counts["有更新"].click()
    assert {item.row.project_id for item in page.items} == {"third"}
    page.counts["待发布"].click()
    assert page.items[0].row == waiting
    page.items[0].main.click()
    assert state.released == ["next"]
    page.counts[""].click()
    assert page.items[0].row == published


def test_recheck_selected_keeps_other_projects_and_cancel_keeps_finished_rows(view):
    page, state, jobs = view
    state.rows = (_row(), _row("second", "Other", file="patch"))
    page.refresh()
    jobs.deliver()
    state.rows = (replace(_row(), published_version="1.7.3-r2"),)
    page.items[0].expand.click()
    _command(page.items[0], "检查更新")
    page.refresh()
    assert len(jobs.pending) == 1
    jobs.deliver()
    assert state.requests[-1] == ("one", "main", True)
    assert len(page.items) == 2 and page.items[0].expand.isChecked()
    assert "1.7.3-r2" in page.items[0].versions.full_text
    page.check_all.click()
    page.stop.click()
    assert jobs.pending[0].stopped
    jobs.deliver()
    assert "已取消" in page.message.text()
    assert len(page.items) == 2 and page.check_all.isEnabled()


def test_narrow_controls_wrap_details_and_saved_progress(view):
    page, state, jobs = view
    title = "<Test>汉化" * 50
    state.rows = (
        replace(
            _row(),
            project_name=title,
            translated=42,
            total=96,
            questionable=3,
            proofread=15,
            variant_name="简体中文版",
            scheme_name="地名音译",
        ),
    )
    page.refresh()
    jobs.deliver()
    item = page.items[0]
    _APP.processEvents()
    assert item.progress is not None
    assert page.legend.isVisible() and "已校对" in page.legend.text()
    assert any("42 / 96" in label and "3 条存疑" in label for label in _labels(item.progress))
    assert item.details.isHidden()
    assert page.minimumSizeHint().width() <= 330
    for button in (item.main, item.expand, item.more):
        assert button.isVisible() and item.rect().contains(button.geometry())
    item.main.setFocus()
    QTest.keyClick(item.main, Qt.Key.Key_Tab)
    assert item.expand.hasFocus()
    QTest.keyClick(item.expand, Qt.Key.Key_Space)
    _APP.processEvents()
    assert item.details.isVisible()
    assert any(title in label for label in _labels(item.details))
    assert any("简体中文版" in label for label in _labels(item.details))
    assert page.minimumSizeHint().width() <= 330


def test_outdated_account_and_delayed_cache_cannot_replace_newer_response(view):
    page, state, jobs = view
    page.refresh()
    page.refresh(project_id="one", refresh=True)
    jobs.deliver(1)
    state.rows = ()
    jobs.deliver()
    assert len(page.items) == 1 and page.items[0].progress is None
    assert not page.legend.isVisible()
    page.check_all.click()
    state.account = None
    page.reset()
    state.rows = (_row(version="delayed"),)
    jobs.deliver()
    assert not page.items and not page.check_all.isEnabled()
    page.connect_account.click()
    assert state.settings
    page.refresh()
    jobs.deliver()
    item = page.items[0]
    assert item.main.text() == "打开工程"
    assert "原版页面" in [action.text() for action in item.menu.actions()]
    assert "检查更新" not in [action.text() for action in item.menu.actions()]
    assert len(state.notices) == 1


def test_errors_and_incomplete_checks_never_claim_zero_updates(view):
    page, state, jobs = view
    page.refresh()
    jobs.pending.pop().failed("网络不可用")
    assert "网络不可用" in page.message.text()
    assert not page.items and page.check_all.isEnabled()
    state.rows, state.errors = (), ("无法打开工程",)
    page.check_all.click()
    jobs.deliver()
    assert not page.items and "无法打开工程" in page.message.text()
    state.errors = ()
    page.check_all.click()
    jobs.deliver()
    assert page.empty.isVisible()
    page.add.click()
    assert state.browsed
    state.rows = (replace(_row(), error="限流，请稍后重试。", update_status="检查失败"),)
    page.refresh(refresh=True)
    jobs.deliver()
    item = page.items[0]
    assert "检查失败" in page.message.text() and any("限流" in text for text in _labels(item))
    assert item.main.text() == "重试"
    assert page.counts["有更新"].text().endswith("—")
    assert "→" not in item.versions.full_text
    assert not state.notices


def test_log_entries_are_plain_text_and_never_advance_file_state(view):
    page, state, jobs = view
    page.refresh()
    jobs.deliver()
    item = page.items[0]
    before = item.versions.full_text
    state.logs = (Changelog("1.8", ("<b>一</b>",)), Changelog("1.8", ("二",)))
    _command(item, "原版更新日志")
    dialog = page.findChild(ChangelogDialog)
    jobs.deliver()
    _APP.processEvents()
    text = "\n".join(_labels(dialog))
    assert text.count("页面版本 1.8") == 2
    assert "没有与所选文件" in text and "<b>一</b>" in text and "二" in text
    assert state.read_mods == ["original"]
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert not dialog.isVisible()
    assert item.versions.full_text == before and not state.notices


@pytest.mark.parametrize(
    ("logs", "message"),
    [
        ((), "尚无更新日志"),
        (NexusError("第 2 页读取失败"), "第 2 页"),
        (NexusError("权限不足", status=403), "权限不足"),
    ],
)
def test_log_failure_empty_and_disconnect_while_loading(view, logs, message):
    page, state, jobs = view
    page.refresh()
    jobs.deliver()
    state.logs = logs
    _command(page.items[0], "原版更新日志")
    jobs.deliver()
    dialog = page.findChild(ChangelogDialog)
    assert message in dialog.status.text()
    if isinstance(logs, NexusError):
        dialog.retry.click()
        state.logs = (Changelog("v1", ("修复",)),) * 11
        jobs.deliver()
        assert dialog.more.isVisible()
        dialog.more.click()
        assert dialog.more.isHidden()
    dialog.reject()
    _command(page.items[0], "原版更新日志")
    state.account = None
    page.reset()
    _APP.processEvents()
    jobs.deliver()
    assert not page.items


def test_notifications_only_for_fresh_checked_file_versions_once_per_project(view):
    page, state, jobs = view
    row = _row()
    state.rows = (
        replace(row, cached=True),
        replace(row, error="网络不可用"),
        replace(row, checked_at=None),
        replace(row, update_status="待核实"),
    )
    page.check_all.click()
    jobs.deliver()
    assert not state.notices
    state.rows = (row, replace(row, variant_id="alternate"), _row("second"))
    for _ in range(2):
        page.check_all.click()
        jobs.deliver()
    assert len(state.notices) == 1 and "2 个工程" in state.notices[0] and "2023-" in state.notices[0]
    state.rows = (_row(version="newer"),)
    page.remind.setChecked(False)
    page.check_all.click()
    jobs.deliver()
    assert len(state.notices) == 1
    page.remind.setChecked(True)
    page.check_all.click()
    jobs.deliver()
    assert len(state.notices) == 2 and "1 个工程" in state.notices[1]
    assert not state.updated and not state.read_mods
