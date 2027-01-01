from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QLabel, QPlainTextEdit, QScrollArea
import pytest

from tests.ui.responsive_layout_support import settle_layout
from transbridge.application.nexus.catalog import Changelog
from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError, Selection
from transbridge.application.nexus.fomod import FomodCoverage, FomodSummary
from transbridge.application.nexus.journal import ReleaseIntent
from transbridge.application.nexus.release import ReleaseService
from transbridge.application.nexus.release_plan import (
    ReleaseArchive,
    ReleaseMetadata,
    ReleasePlan,
    ReleaseScope,
    confirm,
)
from transbridge.persistence.nexus import ReleaseStore
from transbridge.ui.nexus.history import HistoryPage
from transbridge.ui.nexus.manual_review import ManualReviewDialog
from transbridge.ui.nexus.release_review import ReleaseReview

_USER = NexusAccount(41, "Alice")
_PAGE = ModPage(123, "mod", "<b>示例</b>", description="旧正文", can_publish=True)
_FILE = ModFile("mod", "file", "Patch")
_VERSION = FileVersion("file", "version", "1.2", name="Patch", category="main", size_in_bytes=100)


class _Jobs:
    def __init__(self):
        self.pending = []
        self.count = 0

    def submit(self, title, work, done, failed, *, job_type="nexus.query"):
        self.count += 1
        self.pending.append((work, done, failed, f"task-{self.count}", job_type))

    def finish(self, index=0, *, error=""):
        work, done, failed, run_id, job_type = self.pending.pop(index)
        if error:
            failed(error)
            return
        progress = Mock(run_id=run_id)
        try:
            result = work(lambda: False, progress)
        except NexusError as exc:
            failed(str(exc))
        else:
            done(result)
        return job_type


def _interrupted(journal, *, step="changelog", account=_USER, page=_PAGE, run="original", linked=False, fomod=None):
    scope = (
        ReleaseScope(
            generation=1,
            project_id="工程甲",
            translation_version="校订版",
            scheme_id="配音",
            source_ids=("main",),
            adapted_versions=(("main", "1.1"),),
        )
        if linked
        else ReleaseScope(generation=1)
    )
    plan = ReleasePlan(
        account,
        Selection(page),
        ReleaseArchive("中文.zip", 100, "a" * 64, ("示例.esp",), fomod=fomod),
        ReleaseMetadata("Patch", "1.2", changelog="新补丁", page_description="新正文"),
        scope,
    )
    record = journal.reserve(ReleaseIntent.from_plan(confirm(plan, accepted=True)), run)
    for value, evidence in (
        ("upload", {"upload_id": "upload"}),
        ("file", {"file_id": "file", "version_id": "version"}),
        ("changelog", {}),
        ("page", {}),
    ):
        journal.begin(record.release_id, value, run_id=run, previous_entries=() if value == "changelog" else None)
        if value == step:
            break
        journal.finish(record.release_id, value, "done", run_id=run, **evidence)
    return record.release_id


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def history(tmp_path, app):
    path = tmp_path / "releases.sqlite3"
    jobs = _Jobs()
    config = SimpleNamespace(account=_USER, generation=1)
    publisher, catalog = Mock(), Mock()
    catalog.refresh.return_value = Selection(_PAGE, files=(_FILE,))
    catalog.files.return_value = (_FILE,)
    catalog.versions.return_value = (_VERSION,)
    catalog.changelogs.return_value = (Changelog("1.2", ("新补丁",)),)

    def service():
        return ReleaseService(
            account=config.account,
            catalog=catalog,
            publisher=publisher,
            journal=ReleaseStore(path),
            is_current=lambda plan: plan.scope.generation == config.generation,
        )

    connect, release = Mock(), Mock()
    page = HistoryPage(
        None,
        jobs=jobs,
        config=config,
        journal=lambda: ReleaseStore(path),
        service=service,
        on_settings=connect,
        on_open_release=release,
    )
    page.resize(338, 528)
    page.show()
    app.processEvents()
    yield SimpleNamespace(
        page=page,
        jobs=jobs,
        journal=ReleaseStore(path),
        config=config,
        catalog=catalog,
        publisher=publisher,
        connect=connect,
        release=release,
    )
    page.close()
    page.deleteLater()


def _text(widget):
    return "\n".join(label.text() for label in widget.findChildren(QLabel) if not label.isHidden())


def test_restart_requires_explicit_verification_and_only_resumes_unsubmitted_page(history, app):
    page, jobs = history.page, history.jobs
    identity = _interrupted(history.journal, linked=True)
    page.refresh(run_id="original")
    assert not page._refresh.isEnabled() and "正在读取" in page._notice.text()
    jobs.finish()
    assert page._state.text() == "待核实"
    assert page._records.isHidden() and page._resume.isHidden() and page._verify.isEnabled()
    assert not history.catalog.method_calls and not history.publisher.method_calls
    assert not page.findChildren(QPlainTextEdit) and page._details.isHidden()
    assert "示例" in page._page_name.text() and "1.2" in page._file.text()
    assert page._page_name.textFormat() == Qt.TextFormat.PlainText
    assert page._steps["file"][2].text() == "已完成" and page._steps["changelog"][2].text() == "待核实"
    page._toggle.click()
    assert page._details.isVisible()
    for text in ("中文.zip", "版本编号", "version", "工程甲", "校订版", "配音", "main / 1.1"):
        assert text in _text(page._details)
    page._toggle.click()
    app.processEvents()
    for button in (page._manual, page._verify, page._web):
        assert button.isVisible() and page._summary.rect().contains(button.geometry())
    QTest.keyClick(page._verify, Qt.Key.Key_Space)
    assert not page._verify.isEnabled() and not page._resume.isEnabled()
    assert jobs.finish() == "nexus.release"
    jobs.finish()
    assert history.journal.get(identity).state("changelog") == "done"
    assert page._resume.isEnabled() and page._resume.text() == "更新页面"
    assert not history.publisher.method_calls
    page._resume.click()
    jobs.finish()
    jobs.finish()
    history.publisher.update_page.assert_called_once_with("mod", summary=None, description="新正文")
    assert len(history.publisher.method_calls) == 1
    assert history.journal.get(identity).status == "done"
    assert page._resume.isHidden() and page._verify.isHidden() and page._manual.isHidden()
    assert page._state.text() == "已发布" and page._web.isVisible()


def test_manual_evidence_only_marks_original_step_and_allows_explicit_supplement(history, monkeypatch):
    page, jobs = history.page, history.jobs
    identity = _interrupted(history.journal, step="page")
    page.refresh()
    jobs.finish()
    page._toggle.click()
    assert "未关联工程" in _text(page._details)
    assert "汉化范围" not in _text(page._details) and "FOMOD" not in _text(page._details)
    monkeypatch.setattr(ManualReviewDialog, "exec", lambda _: QDialog.DialogCode.Rejected)
    page._manual.click()
    assert not jobs.pending and history.journal.get(identity).status == "unknown"

    def decide(dialog):
        dialog._choice.setCurrentIndex(dialog._choice.findData(False))
        dialog._detail.setText("已在官网核实")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ManualReviewDialog, "exec", decide)
    page._manual.click()
    jobs.finish()
    jobs.finish()
    assert page._state.text() == "部分完成"
    page._toggle.click()
    assert "已在官网核实" in _text(page._details)
    assert history.journal.events(identity)[-1].operator_id == _USER.account_id
    assert not history.publisher.method_calls and page._resume.isEnabled()


def test_fomod_review_is_read_from_the_published_archive_without_changing_the_release_status(history, app):
    summary = FomodSummary(
        scope="all",
        plugins=FomodCoverage(total=9, translated=6, kept=1, untranslated=2, failed=1),
        xml=FomodCoverage(total=3, translated=3, kept=0, untranslated=0, failed=0),
        notices=("部分预览图无法读取。",),
        partial=True,
    )
    identity = _interrupted(history.journal, step="page", fomod=summary)
    history.journal.finish(identity, "page", "done", run_id="original")
    page = history.page
    page.refresh()
    history.jobs.finish()
    assert page._details.isHidden() and "FOMOD" not in _text(page)
    QTest.keyClick(page._toggle, Qt.Key.Key_Space)
    settle_layout(app)
    details = _text(page._details)
    assert "FOMOD · 插件和安装界面" in details
    assert "插件\n已翻译 6 / 9 条" in details and "保留原文 1 条" in details
    assert "未译 2 条（含失败 1 条）" in details and "安装界面\n已翻译 3 / 3 条" in details
    assert "有步骤未完成" in details and summary.notices[0] in details
    assert page._state.text() == "已发布" and page._resume.isHidden()
    assert not history.jobs.pending and not history.catalog.method_calls and not history.publisher.method_calls


def test_retry_displays_the_failure_and_the_original_file_options_before_publishing(history):
    plan = ReleasePlan(
        _USER,
        Selection(_PAGE, _FILE, (_VERSION,)),
        ReleaseArchive("中文.zip", 100, "a" * 64, ("示例.esp",)),
        ReleaseMetadata("Patch", "1.3", archive_previous=True, sync_version=True),
        ReleaseScope(generation=1),
    )
    intent = ReleaseIntent.from_plan(confirm(plan, accepted=True))
    record = history.journal.reserve(intent, "original")
    history.journal.begin(record.release_id, "upload", run_id="original")
    history.journal.finish(record.release_id, "upload", "failed", run_id="original", detail="上传失败，请稍后重试。")
    history.page.refresh()
    history.jobs.finish()
    assert history.page._details.isHidden()
    assert history.page._resume.text() == "重试"
    assert all(text in history.page._hint.text() for text in ("请稍后重试", "归档旧版本", "同步页面版本号"))
    assert not history.publisher.method_calls


def test_file_requires_version_receipt_and_private_text_cannot_be_submitted(history):
    identity = _interrupted(history.journal, step="file")
    dialog = ManualReviewDialog(history.page, history.journal.get(identity), "发布文件版本")
    dialog._choice.setCurrentIndex(dialog._choice.findData(True))
    dialog._detail.setText("已核实")
    assert not dialog._save.isEnabled()
    dialog._file.setText("file")
    dialog._version.setText("version")
    assert dialog._save.isEnabled()
    dialog._detail.setText("https://invalid.test/?key=EXAMPLE&expires=123")
    assert not dialog._save.isEnabled() and "EXAMPLE" not in dialog._hint.text()
    dialog.close()


def test_missing_file_receipt_blocks_replay_until_user_proves_result(history, monkeypatch):
    page, jobs = history.page, history.jobs
    identity = _interrupted(history.journal, step="file")
    page.refresh()
    jobs.finish()
    page._verify.click()
    jobs.finish()
    jobs.finish()
    assert "还不能确定" in page._notice.text()
    assert not page._resume.isEnabled()

    def decide(dialog):
        dialog._choice.setCurrentIndex(dialog._choice.findData(True))
        dialog._detail.setText("已在发布页面核对文件与版本")
        dialog._file.setText("file")
        dialog._version.setText("version")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ManualReviewDialog, "exec", decide)
    page._manual.click()
    jobs.finish()
    jobs.finish()
    updated = history.journal.get(identity)
    assert (updated.file_id, updated.version_id) == ("file", "version")
    assert page._resume.text() == "保存日志和页面"
    assert not history.publisher.method_calls


def test_reconnect_requires_review_of_just_the_remaining_changes(history, monkeypatch):
    page, jobs = history.page, history.jobs
    identity = _interrupted(history.journal, step="page")
    history.journal.finish(identity, "page", "failed", run_id="original")
    history.config.generation += 1
    page.refresh()
    jobs.finish()
    reviews = []

    def review(dialog):
        reviews.append(_text(dialog))
        return QDialog.DialogCode.Rejected if len(reviews) == 1 else QDialog.DialogCode.Accepted

    monkeypatch.setattr(ReleaseReview, "exec", review)
    page._resume.click()
    assert "新正文" in reviews[0] and "旧正文" in reviews[0] and "新补丁" not in reviews[0]
    assert not jobs.pending and not history.publisher.method_calls
    page._resume.click()
    jobs.finish()
    jobs.finish()
    history.publisher.update_page.assert_called_once_with("mod", summary=None, description="新正文")
    assert history.journal.get(identity).status == "done"


def test_reconnect_rechecks_interrupted_reservation_without_publishing(history):
    page, jobs = history.page, history.jobs
    identity = _interrupted(history.journal, step="upload")
    history.journal.finish(identity, "upload", "done", run_id="original", upload_id="upload")
    history.config.generation += 1
    page.refresh()
    jobs.finish()
    assert page._resume.text() == "重新检查"
    page._resume.click()
    jobs.finish()
    jobs.finish()
    record = history.journal.get(identity)
    assert record.status == "failed"
    assert history.journal.find_duplicate(record.intent) is None
    assert not page._resume.isEnabled()
    assert not history.catalog.method_calls and not history.publisher.method_calls


def test_stale_manual_confirmation_cannot_change_a_later_step_of_the_same_run(history, monkeypatch):
    page, jobs = history.page, history.jobs
    identity = _interrupted(history.journal, step="changelog")
    page.refresh()
    jobs.finish()

    def decide(dialog):
        dialog._choice.setCurrentIndex(dialog._choice.findData(True))
        dialog._detail.setText("仅核实日志")
        history.journal.finish(identity, "changelog", "done", run_id="original")
        history.journal.begin(identity, "page", run_id="original")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ManualReviewDialog, "exec", decide)
    page._manual.click()
    jobs.finish()
    jobs.finish()
    assert history.journal.get(identity).state("page") == "sending"
    assert not page._resume.isEnabled() and not history.publisher.method_calls


def test_history_batch_filter_stale_callbacks_disconnect_and_reload_error(history):
    page, jobs = history.page, history.jobs
    _interrupted(history.journal)
    _interrupted(history.journal, page=ModPage(456, "mod2", "第二项", description="旧正文", can_publish=True))
    page.refresh(run_id="original")
    page.refresh(run_id="missing")
    jobs.finish(index=1)
    jobs.finish()
    assert page._records.count() == 0 and "没有" in page._empty_title.text()
    page.refresh(run_id="original")
    jobs.finish()
    assert page._records.count() == 2 and page._records.isVisible()
    QTest.keyClick(page._records, Qt.Key.Key_Down)
    assert "第二项" in page._page_name.text()
    page.refresh()
    history.config.account = NexusAccount(42, "Bob")
    history.config.generation += 1
    page.refresh()
    jobs.finish(index=1)
    jobs.finish()
    assert not page._records.count() and page._details.isHidden() and page._summary.isHidden()
    assert "Bob" in page._empty_title.text()
    page._first.click()
    history.release.assert_called_once()
    page.refresh()
    jobs.finish(error="无法读取本机数据库。")
    assert "无法读取" in page._notice.text() and page._refresh.isEnabled()
    history.config.account = None
    history.config.generation += 1
    page.refresh()
    assert page._refresh.isHidden() and "连接" in page._empty_title.text()
    assert page._connect.isVisible() and page._first.isHidden()
    page._connect.click()
    history.connect.assert_called_once()
    assert not jobs.pending


def test_history_reflows_in_the_scroll_area_and_resets_details_on_keyboard_selection(history, app):
    page = history.page
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(page)
    scroll.resize(330, 430)
    scroll.show()
    try:
        page_title = ModPage(456, "mod2", "天际的晨雾森林" * 10, description="旧正文", can_publish=True)
        summary = FomodSummary(
            scope="plugins",
            plugins=FomodCoverage(total=12800, translated=12800, kept=0, untranslated=0, failed=0),
            xml=FomodCoverage(total=0, translated=0, kept=0, untranslated=0, failed=0),
        )
        _interrupted(history.journal, page=page_title, fomod=summary)
        _interrupted(history.journal)
        page.refresh(run_id="original")
        history.jobs.finish()
        settle_layout(app)
        assert page._records.geometry().bottom() < page._summary.geometry().top()
        assert page._manual.geometry().bottom() < page._steps["upload"][0].geometry().top()
        assert scroll.horizontalScrollBar().maximum() == 0
        QTest.keyClick(page._toggle, Qt.Key.Key_Space)
        settle_layout(app)
        assert page._details.isVisible() and scroll.horizontalScrollBar().maximum() == 0
        details = _text(page._details)
        assert "仅插件" in details and "12,800" in details
        assert "安装界面" not in details and "审校提醒" not in details
        QTest.keyClick(page._records, Qt.Key.Key_Down)
        assert page._details.isHidden()
        scroll.resize(960, 610)
        settle_layout(app)
        assert page._records.geometry().right() < page._summary.geometry().left()
    finally:
        scroll.takeWidget()
        scroll.close()
