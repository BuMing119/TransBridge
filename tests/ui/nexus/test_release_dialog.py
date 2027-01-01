"""Use real forms, local packages and delayed job deliveries without contacting Nexus."""

from dataclasses import replace
import os
from types import SimpleNamespace
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialogButtonBox, QFileDialog, QLabel, QTabWidget
import pytest

from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError, Selection
from transbridge.application.nexus.journal import ReleaseIntent, ReleaseRecord, ReleaseStep
from transbridge.application.nexus.release import ReleaseService
from transbridge.application.nexus.release_plan import ReleaseScope
from transbridge.application.projects.nexus_binding import NexusTarget
from transbridge.config.nexus import NexusPreferences
from transbridge.persistence.nexus import ReleaseStore
from transbridge.ui.nexus.release_dialog import ReleasePage
from transbridge.ui.nexus.release_review import ReleaseReview


class _Jobs:
    def __init__(self):
        self.pending = []

    def submit(self, title, work, done, failed, *, job_type="nexus.query"):
        job = SimpleNamespace(work=work, done=done, failed=failed, cancelled=False, job_type=job_type)
        self.pending.append(job)
        return lambda: setattr(job, "cancelled", True)

    def deliver(self, index=0):
        job = self.pending.pop(index)
        if job.cancelled:
            job.failed("任务已取消。")
            return

        def progress(*args):
            pass

        progress.run_id = "run-1"
        try:
            result = job.work(lambda: job.cancelled, progress)
        except NexusError as exc:
            job.failed(str(exc))
        else:
            job.done(result)


class _Service:
    def __init__(self):
        self.writes = []
        self.previous = None

    def conflict(self, plan):
        return self.previous

    def publish(self, plan, *, progress, cancelled, run_id):
        assert plan.confirmed_digest == plan.request_digest
        assert not cancelled()
        self.writes.append(plan)
        progress("创建文件版本", 1, 1)
        return ReleaseRecord(
            "release-1", run_id, ReleaseIntent.from_plan(plan), (ReleaseStep("file", "done", 1.0),), 0.0, 1.0
        )


def _selection():
    page = ModPage(123, "mod", "汉化页", version="1", summary="原简介", description="[b]原文[/b]", can_publish=True)
    file = ModFile("mod", "file", "Existing")
    version = FileVersion("file", "version", "1.0")
    return Selection(page, file, (version,), version, files=(file,))


@pytest.fixture
def release(tmp_path, own_window):
    archive = tmp_path / "汉化成品.zip"
    with ZipFile(archive, "w") as data:
        data.writestr("Test.esp", b"plugin")
    account = NexusAccount(100, "Tester")
    config = SimpleNamespace(account=account, preferences=NexusPreferences(archive_previous=True))
    state = SimpleNamespace(
        config=config,
        jobs=_Jobs(),
        service=_Service(),
        archive=archive,
        target=_selection(),
        scope=ReleaseScope(generation=1),
        defaults=(),
        history=[],
        navigation=[],
    )
    catalog = SimpleNamespace(refresh=lambda selection: state.target, versions=lambda _: state.target.versions)
    state.page = own_window(
        ReleasePage(
            None,
            jobs=state.jobs,
            catalog=lambda: catalog,
            config=config,
            service=lambda: state.service,
            scope=lambda: state.scope,
            targets=lambda: state.defaults,
            on_result=state.history.append,
            on_browse=lambda: state.navigation.append("browse"),
            on_package=lambda: state.navigation.append("package"),
            on_settings=lambda: state.navigation.append("settings"),
            on_history=lambda: None,
            source_name=lambda source_id: "Test.esp",
            scheme_name=lambda scheme_id: "通用译名",
            project_name=lambda: "示例工程",
            variant_name=lambda: "简体中文",
        )
    )
    state.page.resize(360, 560)
    state.page.show()
    QApplication.processEvents()
    return state


def _prepare(state):
    page = state.page
    page.select(state.target)
    page.set_archive(state.archive)
    page._fields.name.setText("Chinese Translation")
    page._fields.version.setText("2.0")
    state.jobs.deliver()
    state.jobs.deliver()
    assert page._review.isEnabled()


def _open_review(state):
    state.page._review.click()
    state.jobs.deliver()
    QApplication.processEvents()
    dialog = state.page.findChild(ReleaseReview)
    assert dialog and dialog.isVisible()
    return dialog


def _accept(dialog):
    dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()


def _review_text(dialog):
    return "\n".join(label.text() for label in dialog.findChildren(QLabel))


def test_offline_start_exposes_local_actions_and_preserves_a_manual_draft(release):
    page = release.page
    inputs = page._inputs
    assert inputs.browse.isVisible()
    inputs.browse.click()
    release.config.account = None
    page.reset()
    assert not inputs.browse.isVisible() and inputs.connect_account.isVisible()
    assert not page._review.isVisible() and not page._fields.isVisible()
    assert not page._advanced.isVisible() and not page.findChildren(QTabWidget)
    QTest.keyClick(inputs.connect_account, Qt.Key.Key_Space)
    QTest.keyClick(inputs.build, Qt.Key.Key_Space)
    assert release.navigation == ["browse", "settings", "package"]
    assert not release.jobs.pending
    page._start_edit.click()
    page._fields.name.setText("Offline")
    page.refresh()
    assert page._fields.isVisible() and page._fields.name.text() == "Offline"
    page.set_archive(release.archive)
    release.jobs.deliver()
    assert inputs.archive_name.text() == release.archive.name
    assert not page._review.isVisible()


def test_page_and_archive_reflow_and_details_are_disclosed_by_keyboard(release):
    page = release.page
    inputs = page._inputs
    _prepare(release)
    assert page._fields.isVisible() and page._review.isVisible()
    assert inputs.page_name.text() == "汉化页"
    assert "Existing" in inputs.page_info.text() and "1.0" in inputs.page_info.text()
    assert not inputs.members.isVisible() and not page._fields.changelog.isVisible()
    for button, expanded in (
        (inputs.contents, inputs.members),
        (page._fields.details, page._fields.changelog),
        (page._tools, page._advanced),
    ):
        QTest.keyClick(button, Qt.Key.Key_Space)
        assert expanded.isVisible()
        QTest.keyClick(button, Qt.Key.Key_Space)
        assert not expanded.isVisible()
    page.resize(940, 800)
    QApplication.processEvents()
    assert inputs.page_name.mapTo(page, inputs.page_name.rect().center()).x() < 470
    assert inputs.archive_name.mapTo(page, inputs.archive_name.rect().center()).x() > 470
    page.resize(330, 1000)
    QApplication.processEvents()
    assert page.width() == 330
    assert (
        inputs.page_name.mapTo(page, inputs.page_name.rect().center()).y()
        < inputs.archive_name.mapTo(page, inputs.archive_name.rect().center()).y()
    )


def test_archive_picker_works_before_page_selection_and_keeps_file_on_cancel(release, monkeypatch):
    paths = iter((str(release.archive), ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (next(paths), ""))
    page = release.page
    page.choose_archive()
    release.jobs.deliver()
    assert page._inputs.archive_name.text() == release.archive.name
    assert not page._review.isVisible()
    page._inputs.choose.click()
    assert not release.jobs.pending and page._inputs.archive_name.text() == release.archive.name
    page.select(release.target)
    release.jobs.deliver()
    assert page._fields.isVisible() and page._review.isVisible()
    assert not page._review.isEnabled() and "显示名称" in page._status.text()


def test_review_uses_friendly_project_and_scheme_names(release):
    release.scope = ReleaseScope(1, "project", 1, "variant")
    _prepare(release)
    page = release.page
    page.set_archive(release.archive, replace(release.scope, source_ids=("source",), scheme_id="one"))
    release.jobs.deliver()
    text = _review_text(_open_review(release))
    for value in ("示例工程", "简体中文", "通用译名", "Test.esp"):
        assert value in text


def test_display_name_guidance_is_inline_even_before_picking_a_page_or_package(release):
    page = release.page
    page._start_edit.click()
    fields = page._fields
    fields.name.setText("中文汉化")
    assert fields._name_error.isVisible()
    assert "本地文件名可以保留中文" in fields.name.accessibleDescription()
    fields.name.setText("Chinese Translation")
    assert fields._name_error.isHidden() and not fields.name.accessibleDescription()


def test_refresh_can_retry_without_losing_edits_or_reusing_stale_page(release):
    _prepare(release)
    page = release.page
    page._fields.edit_body.setChecked(True)
    page._fields.body.setPlainText("刚写的介绍")
    page._inputs.reload.click()
    release.jobs.pending.pop().failed("网络中断")
    assert not page._review.isEnabled() and page._plan() is None
    assert page._inputs.page_info.text() == "网络中断"
    assert page._inputs.reload.isVisible() and page._inputs.reload.text() == "重试"
    page._inputs.reload.click()
    release.jobs.deliver()
    assert page._plan().metadata.page_description == "刚写的介绍"
    assert page._inputs.reload.text() == "刷新" and page._review.isEnabled()


def test_multifile_staging_distinguishes_preview_for_current_file(release):
    _prepare(release)
    page = release.page
    page._tools.click()
    page._advanced._tool.setCurrentIndex(3)
    page._advanced._batch._add.click()
    assert page._review.text() == "仅预览当前文件"
    page._advanced.clear_batch()
    assert page._review.text() == "发布预览"


def test_verified_archive_single_confirmation_and_explicit_page_diff(release):
    _prepare(release)
    page = release.page
    assert page.width() == 360
    assert "Test.esp" in page._inputs.members.model().stringList()
    assert "汉化成品.zip" in page._inputs.archive_name.text()
    assert "未知" in page._status.text()
    page._fields.edit_body.setChecked(True)
    page._fields.body.setPlainText("[b]发布正文[/b]")
    page._fields.summary.setText("未勾选的内容")
    page._fields.changelog.setPlainText("更新译名")
    QTest.qWait(200)
    dialog = _open_review(release)
    text = _review_text(dialog)
    assert "[b]原文[/b]" in text and "[b]发布正文[/b]" in text
    assert "未勾选的内容" not in text and "更新译名" in text
    assert "归档旧版本" in text and "再分发许可" in text
    assert not release.service.writes
    _accept(dialog)
    assert not page._review.isEnabled() and release.jobs.pending[0].job_type == "nexus.release"
    release.jobs.deliver()
    (plan,) = release.service.writes
    assert plan.metadata.summary is None
    assert plan.metadata.archive_previous and plan.metadata.page_description == "[b]发布正文[/b]"
    assert "已发布" in page._status.text()
    page._history.click()
    assert release.history == ["run-1"]


@pytest.mark.parametrize("key", [Qt.Key.Key_Escape, Qt.Key.Key_Return])
def test_review_defaults_to_return_and_keeps_draft(release, key):
    _prepare(release)
    dialog = _open_review(release)
    QTest.keyClick(dialog, key)
    QApplication.processEvents()
    assert not release.jobs.pending and not release.service.writes
    assert release.page._review.isEnabled()
    assert release.page._fields.name.text() == "Chinese Translation"
    assert release.archive.is_file()


def test_switch_to_new_file_clears_previous_chain_and_archive_option(release):
    _prepare(release)
    release.page._fields.mode.setCurrentIndex(0)
    QTest.qWait(200)
    dialog = _open_review(release)
    _accept(dialog)
    release.jobs.deliver()
    (plan,) = release.service.writes
    assert plan.selection == Selection(release.target.page, files=release.target.files)
    assert not plan.metadata.archive_previous


def test_conflict_goes_directly_to_previous_record(release):
    _prepare(release)
    release.service.previous = SimpleNamespace(run_id="known-run")
    release.page._review.click()
    release.jobs.deliver()
    assert release.history == ["known-run"]
    assert not release.page.findChildren(ReleaseReview)
    assert not release.service.writes


def test_changed_context_and_late_results_do_not_authorize(release):
    _prepare(release)
    dialog = _open_review(release)
    release.scope = replace(release.scope, project_id="another")
    _accept(dialog)
    assert not release.service.writes and not release.jobs.pending
    assert "失效" in release.page._status.text()
    release.page.select(release.target)
    release.page.set_archive(release.archive)
    release.config.account = None
    release.page.reset()
    release.jobs.deliver()
    release.jobs.deliver()
    assert not release.page._review.isEnabled()
    assert not release.page._inputs.members.model().rowCount()
    assert release.page._inputs.connect_account.isVisible()


def test_bad_archive_and_failed_preflight_cannot_reach_review(release):
    page = release.page
    _prepare(release)
    page._fields.name.setText("远程名称")
    QTest.qWait(200)
    assert not page._review.isEnabled() and "本地文件名可以保留中文" in page._fields._name_error.text()
    assert page._fields._name_error.isVisible() and not page._status.text()
    page.set_archive(release.archive)
    page.set_archive(release.archive, expected_sha256="0" * 64)
    release.jobs.deliver(1)
    release.jobs.deliver()
    assert "内容已改变" in page._inputs.archive_info.text()
    assert not page._inputs.members.model().rowCount() and not page._review.isEnabled()


def test_default_target_requires_matching_account_and_output_scope(release):
    state = release
    state.defaults = (
        NexusTarget(123, "mod", "file", 12345),
        NexusTarget(123, "mod", "file", 100, source_ids=("source",), scheme_id="one"),
    )
    state.scope = ReleaseScope(1, "project", 1, "variant")
    page = state.page
    page.refresh()
    page._inputs.load.click()
    assert "其他账号" in page._status.text() and not state.jobs.pending
    page._inputs.chooser.setCurrentIndex(1)
    label = page._inputs.chooser.currentText()
    assert "通用译名" in label and "Test.esp" in label
    assert "source" not in label and "one" not in label
    page._inputs.load.click()
    state.jobs.deliver()
    page.set_archive(state.archive, replace(state.scope, source_ids=("source",), scheme_id="two"))
    state.jobs.deliver()
    assert "不一致" in page._status.text() and page._plan() is None


def test_cancel_before_dispatch_and_recheck_afterwards(release):
    _prepare(release)
    release.page._review.click()
    completed = release.jobs.pending[0]
    release.page._stop.click()
    completed.done((None, "已完成但迟到的检查"))
    release.jobs.deliver()
    assert not release.service.writes and release.page._review.isEnabled()
    assert not release.page.findChildren(ReleaseReview)


def test_batch_uses_one_review_for_multiple_independent_targets(release):
    _prepare(release)
    item = release.page._plan()
    second = replace(
        item,
        selection=Selection(item.selection.page, files=item.selection.files),
        metadata=replace(item.metadata, name="New File", archive_previous=False),
    )
    release.page._advanced.batch_requested.emit((item, second))
    release.jobs.deliver()
    dialog = release.page.findChild(ReleaseReview)
    text = _review_text(dialog)
    assert "New File" in text and "Chinese Translation" in text
    _accept(dialog)
    release.jobs.deliver()
    assert [plan.metadata.name for plan in release.service.writes] == ["Chinese Translation", "New File"]


def test_unsent_fields_survive_return_to_project_without_reusing_an_old_approval(release):
    _prepare(release)
    page = release.page
    page._fields.edit_body.setChecked(True)
    page._fields.body.setPlainText("限定原页面的正文")
    page._fields.changelog.setPlainText("本地草稿")
    original = release.scope
    release.scope = replace(original, project_id="unrelated")
    page.refresh()
    assert not page._fields.name.text()
    assert not page._fields.body.toPlainText()
    assert not page._plan()
    release.scope = original
    page.refresh()
    assert page._fields.name.text() == "Chinese Translation"
    assert page._fields.changelog.toPlainText() == "本地草稿"
    assert not page._fields.edit_body.isChecked()
    assert not page._plan() and not page._review.isEnabled()


@pytest.mark.parametrize("field", ["project_revision", "variant_revision"])
def test_revision_invalidates_previous_package_and_keeps_migration_counts(release, field):
    release.scope = ReleaseScope(1, "project", 2, "variant", variant_revision=2)
    _prepare(release)
    diff = SimpleNamespace(added=1, changed=2, removed=0, unverified=0)
    adaptation = SimpleNamespace(source_ids=("source",), version_id="v1")
    release.page.set_migration("project", ("source",), SimpleNamespace(differences=[diff], nexus_adaptation=adaptation))
    release.scope = replace(release.scope, **{field: 3})
    release.page.refresh()
    assert release.page._advanced._migration.changed == 2
    assert not release.page._plan()


def test_target_changed_after_approval_shows_old_and_new_versions_without_upload(release, tmp_path):
    journal = ReleaseStore(tmp_path / "releases.sqlite3")
    catalog = SimpleNamespace(refresh=lambda target: release.target)
    release.service = ReleaseService(
        account=release.config.account,
        catalog=catalog,
        publisher=None,  # Any upload would fail this test.
        journal=journal,
        is_current=lambda plan: True,
    )
    _prepare(release)
    dialog = _open_review(release)
    _accept(dialog)
    version = FileVersion("file", "other", "1.1")
    release.target = replace(release.target, versions=(*release.target.versions, version))
    release.jobs.deliver()
    (record,) = journal.list_records(100)
    assert record.state("upload") == "failed" and not record.upload_id
    message = release.page._status.text()
    assert "1.0" in message and "1.1" in message
