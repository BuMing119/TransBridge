from __future__ import annotations

import os
from threading import Event, get_ident

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QPushButton, QVBoxLayout, QWidget
import pytest

from transbridge.ui.operations import categorized_upload_dialog as module
from transbridge.ui.operations.categorized_upload_dialog import (
    CategorizedUploadDialog,
    FileOption,
    SourceOption,
    UploadReceipt,
)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class _Signal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self, *args):
        for callback in self.callbacks:
            callback(*args)


class DeferredWorker:
    def __init__(self, fn, **_kwargs):
        self.fn = fn
        self.result = _Signal()
        self.error = _Signal()
        self.finished = _Signal()
        self.progress = _Signal()

    def start(self):
        pass

    def complete(self):
        try:
            self.result.emit(self.fn())
        except Exception as exc:
            self.error.emit(str(exc))
        self.finished.emit()


@pytest.fixture
def worker_queue(monkeypatch):
    workers = []

    def create(fn, **kwargs):
        worker = DeferredWorker(fn, **kwargs)
        workers.append(worker)
        return worker

    monkeypatch.setattr(module, "ApiWorker", create)
    return workers


def _sources():
    return (
        SourceOption("a", "主体.esp", (FileOption("a:people", "主体.esp/人名.json", 3),)),
        SourceOption("b", "扩展.esp", (FileOption("b:items", "扩展.esp/物品.json", 5),)),
    )


def _dialog(**overrides):
    options = {
        "load_preview": lambda _progress, _cancel: _sources(),
        "upload": lambda _selection, _progress, _cancel: UploadReceipt(8, 0),
    }
    options.update(overrides)
    return CategorizedUploadDialog("汉化工程", "正式版", "云端汉化", **options)


@pytest.fixture
def dialog(qapp, worker_queue):
    subject = _dialog()
    subject.show()
    qapp.processEvents()
    worker_queue[-1].complete()
    yield subject
    if subject._worker is not None:
        subject.reject()
        worker_queue[-1].complete()
    subject.close()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_selection_runs_once_then_done_dismisses_the_compact_receipt(qapp, worker_queue):
    uploaded = []
    subject = CategorizedUploadDialog(
        "工程",
        "版本",
        "云端",
        load_preview=lambda *_args: _sources(),
        upload=lambda selection, *_args: uploaded.append(selection) or UploadReceipt(8, 0),
    )
    subject.show()
    qapp.processEvents()
    assert not subject._upload_button.isEnabled()
    worker_queue[-1].complete()
    assert subject._upload_button.isEnabled()
    assert subject._upload_button.text() == "上传所选分类"
    assert subject._files.columnCount() == 2
    assert all("对照" not in widget.text() for widget in subject.findChildren((QPushButton, QLabel)))
    selection_height = subject.height()
    subject._upload_button.click()
    assert not subject._files.isVisible()
    assert subject._transfer.progress.isVisible()
    subject._progress_mailbox.publish(1, 2, "正在回读核验远端文件")
    subject._consume_progress()
    assert subject._transfer.count.isVisible()
    assert subject._transfer.count.text() == "已处理 1/2 个文件（50%）"
    assert not subject._transfer.progress.isTextVisible()
    assert subject._transfer.status.text() == "正在上传所选文件"
    assert subject.height() < selection_height
    worker_queue[-1].complete()
    assert subject._transfer.heading.text() == "上传完成"
    assert not subject._transfer.progress.isVisible()
    assert not subject._transfer.count.isVisible()
    assert not subject._upload_button.isVisible()
    assert subject._cancel.text() == "完成"
    assert subject._transfer.status.text() == "已更新 8 个文件"
    subject._upload_button.click()
    assert len(worker_queue) == 2
    assert [selection.source_ids for selection in uploaded] == [("a", "b")]
    subject._cancel.click()
    assert not subject.isVisible()


def test_loading_only_previews_local_files_and_never_uploads(qapp, worker_queue):
    calls = []
    subject = _dialog(
        load_preview=lambda _progress, _cancel: calls.append("preview") or _sources(),
        upload=lambda *_args: calls.append("upload"),
    )
    qapp.processEvents()
    assert calls == []
    assert not subject._upload_button.isEnabled()
    worker_queue[-1].complete()
    assert calls == ["preview"]
    assert subject.selection().source_ids == ("a", "b")
    assert subject.selection().file_keys == ("a:people", "b:items")
    assert subject._upload_button.isEnabled()
    assert subject._reload_button.isHidden()
    assert "2 个插件、2 个分类文件，共 8 条词条" in subject._summary.text()
    assert "汉化工程" in subject._scope.text()
    assert "正式版" in subject._scope.text()
    assert "云端汉化" in subject._scope.text()
    subject.close()


@pytest.mark.parametrize("categorized", [False, True])
def test_upload_window_keeps_chosen_layout_and_allows_multiple_plugins(qapp, worker_queue, categorized):
    calls = []
    plain_sources = tuple(
        SourceOption(
            source.source_id, source.label, (FileOption(f"{source.source_id}:plain", f"{source.label}.json", 1),)
        )
        for source in _sources()
    )

    sources = _sources() if categorized else plain_sources
    file_label = "分类文件" if categorized else "文件"

    def preview(_progress, _cancel, *, source_ids):
        calls.append(("preview", source_ids))
        return tuple(source for source in sources if source.source_id in source_ids)

    def upload(selection, _progress, _cancel):
        calls.append(("upload", selection))
        return UploadReceipt(1, 0)

    subject = _dialog(
        load_catalog=lambda *_args: (SourceOption("a", "主体.esp", (), False), SourceOption("b", "扩展.esp", (), True)),
        load_preview=preview,
        upload=upload,
        batch=None,
        categorized=categorized,
    )
    subject.show()
    try:
        qapp.processEvents()
        worker_queue[-1].complete()
        assert subject.selection().source_ids == ("b",)
        assert subject.windowTitle() == ("分类上传到 ParaTranz" if categorized else "普通上传到 ParaTranz")
        assert subject.findChildren(QComboBox) == [subject._mode]
        assert subject._scope.text().endswith("ParaTranz 项目：云端汉化")
        assert not subject._upload_button.isEnabled()
        subject._load_sources()
        worker_queue[-1].complete()
        assert calls == [("preview", ("b",))]
        expected = sources[1].files[0]
        assert subject._files.topLevelItem(0).text(0) == expected.path
        assert f"1 个插件、1 个{file_label}" in subject._summary.text()

        select_plugins, clear_plugins = subject._source_actions
        assert select_plugins.isEnabled()
        select_plugins.click()
        assert subject.selection().source_ids == ("a", "b")
        assert not subject._upload_button.isEnabled()
        subject._load_sources()
        assert clear_plugins.isEnabled()
        worker_queue[-1].complete()
        assert calls == [("preview", ("b",)), ("preview", ("a",))]
        assert f"2 个插件、2 个{file_label}" in subject._summary.text()
        assert not select_plugins.isEnabled()
        clear_plugins.click()
        assert subject.selection().source_ids == ()
        assert select_plugins.isEnabled() and not clear_plugins.isEnabled()
        assert not subject._upload_button.isEnabled()
        assert not subject._preview_timer.isActive()
        assert subject.selection().file_keys == ()
        workers_before = len(worker_queue)
        select_plugins.click()
        subject._load_sources()
        assert len(worker_queue) == workers_before
        assert calls == [("preview", ("b",)), ("preview", ("a",))]
        subject._files.topLevelItem(0).setCheckState(0, Qt.CheckState.Unchecked)
        subject._upload_button.click()
        assert not subject._mode.isEnabled()
        worker_queue[-1].complete()
        assert calls[-1] == ("upload", module.Selection(("b",), (expected.file_key,)))

        assert subject._transfer.heading.text() == "上传完成"
    finally:
        subject.close()


def test_toggling_cached_plugins_updates_files_immediately_without_reloading(qapp, worker_queue):
    calls = []

    def preview(_progress, _cancel, *, source_ids):
        calls.append(source_ids)
        return tuple(source for source in _sources() if source.source_id in source_ids)

    subject = _dialog(
        load_catalog=lambda *_args: (SourceOption("a", "主体.esp", (), True), SourceOption("b", "扩展.esp", (), True)),
        load_preview=preview,
        batch=None,
    )
    subject.show()
    try:
        qapp.processEvents()
        worker_queue[-1].complete()
        subject._load_sources()
        worker_queue[-1].complete()
        assert calls == [("a", "b")]
        workers_before = len(worker_queue)

        subject._source_list.item(0).setCheckState(Qt.CheckState.Unchecked)
        assert len(worker_queue) == workers_before
        assert not subject._preview_timer.isActive()
        assert subject._upload_button.isEnabled()
        assert subject.selection().file_keys == ("b:items",)
        assert "1 个插件、1 个分类文件，共 5 条词条" in subject._summary.text()

        subject._source_list.item(0).setCheckState(Qt.CheckState.Checked)
        assert len(worker_queue) == workers_before
        assert not subject._preview_timer.isActive()
        assert subject.selection().file_keys == ("a:people", "b:items")
        assert "2 个插件、2 个分类文件，共 8 条词条" in subject._summary.text()
        assert calls == [("a", "b")]
    finally:
        subject.close()


def test_checking_another_plugin_during_preview_load_keeps_ui_interactive_and_queues_missing(qapp, worker_queue):
    calls = []

    def preview(_progress, _cancel, *, source_ids):
        calls.append(source_ids)
        return tuple(source for source in _sources() if source.source_id in source_ids)

    subject = _dialog(
        load_catalog=lambda *_args: (SourceOption("a", "主体.esp", (), True), SourceOption("b", "扩展.esp", (), False)),
        load_preview=preview,
        batch=None,
    )
    subject.show()
    try:
        qapp.processEvents()
        worker_queue[-1].complete()
        subject._load_sources()
        assert subject._source_list.isEnabled()
        assert subject._files.isEnabled()
        assert subject._mode.isEnabled()
        assert not subject._upload_button.isEnabled()

        subject._source_list.item(1).setCheckState(Qt.CheckState.Checked)
        assert not subject._cancel_event.is_set()
        assert "2 个插件（2 个加载中）" in subject._summary.text()

        worker_queue[-1].complete()
        assert subject.selection().file_keys == ("a:people",)
        assert calls == [("a",)]
        assert len(worker_queue) == 3
        assert not subject._upload_button.isEnabled()

        worker_queue[-1].complete()
        assert calls == [("a",), ("b",)]
        assert subject.selection().file_keys == ("a:people", "b:items")
        assert "2 个插件、2 个分类文件，共 8 条词条" in subject._summary.text()
        assert subject._upload_button.isEnabled()
    finally:
        subject.close()


def test_unchecking_only_loading_plugin_cancels_obsolete_load_cleanly(qapp, worker_queue):
    calls = []

    def preview(_progress, _cancel, *, source_ids):
        calls.append(source_ids)
        return tuple(source for source in _sources() if source.source_id in source_ids)

    subject = _dialog(
        load_catalog=lambda *_args: (SourceOption("a", "主体.esp", (), True), SourceOption("b", "扩展.esp", (), False)),
        load_preview=preview,
        batch=None,
    )
    subject.show()
    try:
        qapp.processEvents()
        worker_queue[-1].complete()
        subject._load_sources()
        worker_queue[-1].complete()
        assert subject._upload_button.isEnabled()

        subject._source_list.item(1).setCheckState(Qt.CheckState.Checked)
        subject._load_sources()
        assert subject._worker is not None
        subject._source_list.item(1).setCheckState(Qt.CheckState.Unchecked)
        assert subject._cancel_event.is_set()
        assert subject._load_obsolete

        worker_queue[-1].complete()
        assert subject._worker is None
        assert subject._transfer.status.text() == ""
        assert subject.selection().source_ids == ("a",)
        assert subject.selection().file_keys == ("a:people",)
        assert subject._upload_button.isEnabled()
    finally:
        subject.close()


@pytest.mark.parametrize("user_cancel", [False, True])
def test_cancelled_preview_exception_follows_latest_selection_unless_user_cancelled(qapp, worker_queue, user_cancel):
    calls = []

    def preview(_progress, cancel, *, source_ids):
        calls.append(source_ids)
        if cancel.is_set():
            raise RuntimeError("读取已中断")
        return tuple(source for source in _sources() if source.source_id in source_ids)

    subject = _dialog(
        load_catalog=lambda *_: (SourceOption("a", "A.esp", (), True), SourceOption("b", "B.esp", (), False)),
        load_preview=preview,
        batch=None,
    )
    try:
        qapp.processEvents()
        worker_queue[-1].complete()
        subject._load_sources()
        subject._source_list.item(0).setCheckState(Qt.CheckState.Unchecked)
        subject._source_list.item(1).setCheckState(Qt.CheckState.Checked)
        if user_cancel:
            subject.reject()
        worker_queue[-1].complete()
        assert calls == [("a",)]
        if user_cancel:
            assert "已取消读取" in subject._transfer.status.text()
            assert subject._worker is None and not subject._preview_timer.isActive()
        else:
            assert "失败" not in subject._transfer.status.text()
            worker_queue[-1].complete()
            assert calls == [("a",), ("b",)]
            assert subject.selection().file_keys == ("b:items",)
            assert subject._upload_button.isEnabled()
    finally:
        subject.close()


def test_checking_files_updates_summary_without_rebuilding_tree_or_reloading(qapp, worker_queue):
    calls = []

    def preview(_progress, _cancel, *, source_ids):
        calls.append(source_ids)
        return tuple(source for source in _sources() if source.source_id in source_ids)

    subject = _dialog(
        load_catalog=lambda *_args: (SourceOption("a", "主体.esp", (), True), SourceOption("b", "扩展.esp", (), True)),
        load_preview=preview,
        batch=None,
    )
    subject.show()
    try:
        qapp.processEvents()
        worker_queue[-1].complete()
        subject._load_sources()
        worker_queue[-1].complete()
        first_item = subject._files.topLevelItem(0)
        workers_before = len(worker_queue)

        first_item.setCheckState(0, Qt.CheckState.Unchecked)
        assert subject._files.topLevelItem(0) is first_item
        assert len(worker_queue) == workers_before
        assert calls == [("a", "b")]
        assert "1 个分类文件，共 5 条词条" in subject._summary.text()
    finally:
        subject.close()


def test_unified_dialog_displays_single_plugin_as_text(qapp, worker_queue):
    subject = _dialog(load_catalog=lambda *_args: (SourceOption("a", "主体.esp", ()),), batch=None)
    subject.show()
    try:
        qapp.processEvents()
        worker_queue[-1].complete()
        assert subject._source_list.isHidden()
        assert all(button.isHidden() for button in subject._source_actions)
        assert subject._single_source_label.isVisible()
        assert subject._single_source_label.text() == "主体.esp"
        assert subject.selection().source_ids == ("a",)
    finally:
        subject.close()


@pytest.mark.parametrize("batch", [False, True])
def test_upload_scope_never_offers_legacy_migration(qapp, worker_queue, batch):
    subject = _dialog(batch=batch)
    qapp.processEvents()
    worker_queue[-1].complete()
    try:
        assert subject.findChildren(QCheckBox) == []
        assert "增量保留云端其他词条" in subject._mode.currentText()
    finally:
        subject.close()


def test_unchecking_files_updates_summary_and_empty_selection_blocks_upload(dialog, worker_queue):
    dialog._files.topLevelItem(0).setCheckState(0, Qt.CheckState.Unchecked)
    assert dialog._upload_button.isEnabled()
    assert dialog.selection().file_keys == ("b:items",)
    assert "1 个分类文件，共 5 条词条" in dialog._summary.text()
    dialog._files.topLevelItem(1).setCheckState(0, Qt.CheckState.Unchecked)
    assert not dialog._upload_button.isEnabled()
    workers_before = len(worker_queue)
    dialog._request_upload()
    assert len(worker_queue) == workers_before


def test_file_bulk_buttons_change_only_files_in_the_displayed_plugin_scope(dialog):
    select_files, clear_files = dialog._file_actions
    clear_files.click()
    assert dialog.selection().source_ids == ("a", "b")
    assert dialog.selection().file_keys == ()
    assert not clear_files.isEnabled()
    assert not dialog._upload_button.isEnabled()
    assert "0 个分类文件，共 0 条词条" in dialog._summary.text()

    hidden = dialog._source_list.item(1)
    hidden.setCheckState(Qt.CheckState.Unchecked)
    select_files.click()
    assert dialog.selection().file_keys == ("a:people",)
    assert dialog._upload_button.isEnabled()
    assert not select_files.isEnabled()

    hidden.setCheckState(Qt.CheckState.Checked)
    assert dialog.selection().file_keys == ("a:people",)
    select_files.click()
    assert dialog.selection().file_keys == ("a:people", "b:items")
    assert "2 个分类文件，共 8 条词条" in dialog._summary.text()


def test_source_selection_is_passed_directly_to_upload_without_migration(dialog, worker_queue):
    captured = []
    dialog._upload = lambda selection, *_args: captured.append(selection) or UploadReceipt(5, 0)
    dialog._source_list.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert dialog._upload_button.isEnabled()
    assert dialog._files.topLevelItemCount() == 1
    assert dialog.selection().source_ids == ("b",)
    dialog._upload_button.click()
    worker_queue[-1].complete()
    assert captured == [module.Selection(("b",), ("b:items",))]


def test_running_upload_keeps_captured_selection_and_cannot_start_twice(dialog, worker_queue):
    captured = []
    dialog._upload = lambda selection, *_args: captured.append(selection) or UploadReceipt(8, 0)
    dialog._upload_button.click()
    assert not dialog._files.isEnabled()
    dialog._files.topLevelItem(0).setCheckState(0, Qt.CheckState.Unchecked)
    workers_before = len(worker_queue)
    dialog._request_upload()
    assert len(worker_queue) == workers_before
    worker_queue[-1].complete()
    assert captured == [module.Selection(("a", "b"), ("a:people", "b:items"))]
    assert not dialog._files.isVisible()
    assert not dialog._upload_button.isEnabled()


@pytest.mark.parametrize("cancelled", [False, True])
def test_local_load_failure_or_cancellation_can_reload_without_upload(qapp, worker_queue, cancelled):
    subject = _dialog()
    qapp.processEvents()
    worker = worker_queue[-1]
    if cancelled:
        subject.reject()
        worker.complete()
        assert "已取消读取分类" in subject._transfer.status.text()
    else:
        worker.error.emit("工程读取失败")
        worker.finished.emit()
        assert "工程读取失败" in subject._transfer.status.text()
    assert not subject._upload_button.isEnabled()
    assert not subject._reload_button.isHidden()
    subject._reload_button.click()
    worker_queue[-1].complete()
    assert subject._upload_button.isEnabled()
    assert subject._reload_button.isHidden()
    subject.close()


def test_cancel_keeps_running_worker_alive_and_preserves_partial_receipt(dialog, worker_queue):
    dialog._upload = lambda _selection, _progress, cancel: UploadReceipt(3, 0, 5 if cancel.is_set() else 0)
    dialog._upload_button.click()
    worker = worker_queue[-1]
    dialog.close()
    assert dialog.isVisible()
    assert dialog._worker is worker
    assert dialog._cancel_event.is_set()
    assert not dialog._cancel.isEnabled()
    worker.complete()
    assert dialog._worker is None
    assert not dialog._upload_button.isVisible()
    assert dialog._transfer.heading.text() == "上传已取消"
    assert dialog._transfer.status.text() == "已更新 3 个文件 · 已取消 5 个文件"


def test_upload_error_restores_direct_retry(dialog, worker_queue):
    dialog._upload_button.click()
    worker = worker_queue[-1]
    dialog._progress_mailbox.publish(1, 8, "正在上传")
    worker.error.emit("请求超时，结果需要核对")
    worker.finished.emit()
    assert dialog._transfer.heading.text() == "上传失败"
    assert dialog._transfer.details.isHidden()
    dialog._transfer.toggle.click()
    assert dialog._transfer.details.isVisible()
    assert "请求超时" in dialog._transfer.details.toPlainText()
    dialog._change_selection.click()
    assert dialog._files.isEnabled()
    assert dialog._upload_button.isEnabled()
    assert dialog._files.isVisible()
    assert not dialog._progress_timer.isActive()


def test_cancel_queued_after_success_keeps_confirmed_receipt(dialog, worker_queue):
    dialog._upload_button.click()
    worker = worker_queue[-1]
    worker.result.emit(UploadReceipt(2, 0))
    dialog.reject()
    worker.finished.emit()
    assert dialog._transfer.heading.text() == "上传完成"
    assert dialog._transfer.status.text() == "已更新 2 个文件"
    assert dialog._change_selection.isHidden()


def test_partial_upload_reports_success_failure_and_pending_for_direct_retry(dialog, worker_queue):
    dialog._upload = lambda _selection, _progress, _cancel: UploadReceipt(
        3,
        1,
        0,
        ("主体.esp/人名.json：成功", "扩展.esp/物品.json：请求失败"),
        pending_count=4,
        unchanged_count=2,
    )
    dialog._upload_button.click()
    assert not dialog._files.isEnabled()
    assert not dialog._upload_button.isEnabled()
    worker_queue[-1].complete()
    assert dialog._transfer.heading.text() == "上传未全部完成"
    assert (
        dialog._transfer.status.text() == "已更新 1 个文件 · 无变化 2 个文件 · 失败或待核实 1 个文件 · 待处理 4 个文件"
    )
    assert not dialog._transfer.details.isVisible()
    dialog._transfer.toggle.click()
    assert dialog._transfer.details.isVisible()
    assert "主体.esp/人名.json：成功" in dialog._transfer.details.toPlainText()
    assert "扩展.esp/物品.json：请求失败" in dialog._transfer.details.toPlainText()
    dialog._change_selection.click()
    assert dialog._upload_button.isVisible() and dialog._upload_button.isEnabled()


def test_receipt_details_keep_window_and_footer_in_place(qapp, dialog, worker_queue):
    lines = tuple(f"文件 {i} 已更新" for i in range(100))
    dialog._upload = lambda *_args: UploadReceipt(100, 0, details=lines)
    dialog._upload_button.click()
    worker_queue[-1].complete()
    qapp.processEvents()
    for size in (dialog.size(), dialog.size().expandedTo(dialog.size() * 1.3)):
        dialog.resize(size)
        qapp.processEvents()
        geometry, footer = dialog.geometry(), dialog._cancel.geometry()
        for opened in (True, False, True, False):
            dialog._transfer.toggle.click()
            qapp.processEvents()
            assert dialog._transfer.details.isVisible() == opened
            assert dialog.geometry() == geometry and dialog._cancel.geometry() == footer
            if opened:
                assert dialog._transfer.details.verticalScrollBar().maximum() > 0


def test_cancellation_before_remote_reads_does_not_claim_empty_upload_completed(dialog, worker_queue):
    dialog._upload = lambda *_args: UploadReceipt(0, 0, details=("已取消，尚未读取云端",))
    dialog._upload_button.click()
    dialog.reject()
    worker_queue[-1].complete()
    assert dialog._transfer.heading.text() == "上传已取消"
    assert "尚未读取云端" in dialog._transfer.details.toPlainText()
    assert dialog._change_selection.isVisible()


def test_conflicts_are_reported_in_upload_result_with_reason(dialog, worker_queue):
    dialog._upload = lambda *_args: UploadReceipt(2, 0, details=("一条归属待确认",), pending_count=1)
    dialog._upload_button.click()
    worker_queue[-1].complete()
    assert dialog._transfer.status.text() == "已更新 2 个文件 · 待处理 1 个文件"
    assert "一条归属待确认" in dialog._transfer.details.toPlainText()
    assert dialog._change_selection.isVisible()


def test_all_application_callbacks_run_on_background_workers(qapp):
    main_thread = get_ident()
    observed_threads = []

    def load_preview(progress, _cancel):
        observed_threads.append(get_ident())
        progress(1, 1, "工程已读取")
        return _sources()

    def upload(_selection, _progress, _cancel):
        observed_threads.append(get_ident())
        return UploadReceipt(7, 1, retry_count=1)

    def retry_upload(_progress, _cancel):
        observed_threads.append(get_ident())
        return UploadReceipt(1, 0)

    def settle(subject):
        for _ in range(200):
            qapp.processEvents()
            if subject._worker is None:
                return
            QTest.qWait(5)
        pytest.fail("后台分类上传操作未结束")

    subject = _dialog(load_preview=load_preview, upload=upload, retry_upload=retry_upload)
    subject.show()
    settle(subject)
    subject._upload_button.click()
    settle(subject)
    assert subject._retry_button.isVisible()
    subject._retry_button.click()
    settle(subject)
    assert len(observed_threads) == 3
    assert all(thread != main_thread for thread in observed_threads)
    assert subject._transfer.heading.text() == "补传完成"
    assert subject._transfer.status.text() == "已更新 1 个文件"
    assert subject._retry_button.isHidden()
    assert not subject._upload_button.isVisible()
    subject.close()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_burst_progress_flushes_once_before_terminal_receipt(dialog, worker_queue, monkeypatch):
    rendered = []
    original_render = dialog._render_progress

    def render(current, total, message):
        rendered.append((current, total, message))
        original_render(current, total, message)

    def upload(_selection, progress, _cancel):
        for current in range(1, 20_001):
            progress(current, 20_000, "正在保存已确认的关联")
        return UploadReceipt(20_000, 0)

    monkeypatch.setattr(dialog, "_render_progress", render)
    dialog._upload = upload
    dialog._upload_button.click()
    worker = worker_queue[-1]
    mailbox = dialog._progress_mailbox
    assert dialog._progress_timer.isActive()
    worker.complete()
    assert rendered == [(20_000, 20_000, "正在保存已确认的关联")]
    assert worker.progress.callbacks == []
    assert dialog._transfer.progress.text() == "已处理 20000/20000 个文件（100%）"
    assert dialog._transfer.status.text() == "已更新 20,000 个文件"
    assert not dialog._progress_timer.isActive()
    assert dialog._progress_mailbox is None
    mailbox.publish(1, 20_000, "晚到的旧进度")
    assert mailbox.take() is None


def test_cancel_status_survives_timer_progress_and_preserves_partial_receipt(dialog, worker_queue):
    dialog._upload = lambda *_args: UploadReceipt(7, 0, 19_993)
    dialog._upload_button.click()
    dialog._progress_mailbox.publish(7, 20_000, "正在保存关联")
    dialog.reject()
    cancelling = dialog._transfer.status.text()
    dialog._consume_progress()
    assert dialog._transfer.status.text() == cancelling
    assert dialog._transfer.progress.text() == "已处理 7/20000 个文件（0%）"
    worker_queue[-1].complete()
    assert dialog._transfer.status.text() == "已更新 7 个文件 · 已取消 19,993 个文件"
    assert not dialog._progress_timer.isActive()


def test_old_worker_events_do_not_finish_or_overwrite_a_new_operation(dialog, worker_queue):
    dialog._upload_button.click()
    old_worker = worker_queue[-1]
    old_mailbox = dialog._progress_mailbox
    old_worker.error.emit("网络异常")
    old_worker.finished.emit()
    dialog._change_selection.click()
    dialog._upload_button.click()
    active_worker = worker_queue[-1]
    active_mailbox = dialog._progress_mailbox
    old_mailbox.publish(200, 200, "旧进度")
    old_worker.result.emit(UploadReceipt(0, 100))
    old_worker.error.emit("旧错误")
    old_worker.finished.emit()
    assert dialog._worker is active_worker
    assert dialog._progress_mailbox is active_mailbox
    assert dialog._outcome is None
    assert dialog._error is None
    active_mailbox.publish(0, 0, "正在读取云端文件")
    dialog._consume_progress()
    assert dialog._transfer.progress.maximum() == 0
    assert dialog._transfer.progress.format() == "处理中…"
    assert dialog._transfer.status.text() == "正在上传所选文件"
    assert dialog._transfer.progress.toolTip() == "正在读取云端文件"
    active_worker.complete()
    assert not dialog._upload_button.isVisible()


def test_progress_does_not_reapply_unchanged_semantic_style(dialog, monkeypatch):
    styled = []
    monkeypatch.setattr(module.ComponentStyle, "apply_state", lambda widget, state: styled.append((widget, state)))
    for current in range(100):
        dialog._render_progress(current, 100, f"正在处理 {current}")
    assert styled == []
    dialog._transfer.set_status("失败", module.SemanticState.ERROR)
    dialog._transfer.set_status("另一个错误", module.SemanticState.ERROR)
    assert styled == [(dialog._transfer.status, module.SemanticState.ERROR)]


@pytest.mark.parametrize(
    "details", [tuple(f"文件 {i}：成功" for i in range(20_000)), ("详细原因" * 20_000,), ("详细原因\n" * 20_000,)]
)
def test_large_receipt_details_have_a_visible_rendering_limit(dialog, details):
    dialog._render_receipt(UploadReceipt(20_000, 0, details=details))
    text = dialog._transfer.details.toPlainText()
    assert len(text) < 32_100
    assert len(text.splitlines()) <= 201
    assert "已截断显示；统计包含全部结果" in text
    assert dialog._transfer.status.text() == "已更新 20,000 个文件"


def test_twenty_thousand_background_updates_keep_gui_heartbeat_responsive(qapp, monkeypatch):
    published, release = Event(), Event()
    worker_threads, render_threads, rendered, heartbeat = [], [], [], []
    main_thread = get_ident()
    original_render = module.CategorizedUploadDialog._render_progress

    def load_preview(progress, _cancel):
        worker_threads.append(get_ident())
        for current in range(1, 20_001):
            progress(current, 20_000, "正在保存关联")
        published.set()
        if not release.wait(5):
            raise TimeoutError("测试未释放后台线程")
        return _sources()

    def render(subject, current, total, message):
        render_threads.append(get_ident())
        rendered.append(current)
        original_render(subject, current, total, message)

    monkeypatch.setattr(module.CategorizedUploadDialog, "_render_progress", render)
    timer = QTimer()
    timer.setInterval(10)
    timer.timeout.connect(lambda: heartbeat.append(get_ident()))
    timer.start()
    subject = _dialog(load_preview=load_preview)
    subject.show()
    try:
        for _ in range(200):
            QTest.qWait(5)
            if published.is_set() and rendered and len(heartbeat) >= 5:
                break
        assert published.is_set()
        assert len(worker_threads) == 1
        assert worker_threads[0] != main_thread
        assert render_threads and all(thread == main_thread for thread in render_threads)
        assert rendered[-1] == 20_000
        assert len(rendered) < 20
        assert len(heartbeat) >= 5
        assert subject._transfer.progress.text() == "已处理 20000/20000 个文件（100%）"
        assert subject._worker is not None
    finally:
        release.set()
        for _ in range(200):
            QTest.qWait(5)
            if subject._worker is None:
                break
        timer.stop()
        subject.close()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert subject._worker is None


def test_window_modal_upload_keeps_heartbeat_and_cancel_then_restores_parent(qapp):
    parent = QWidget()
    layout = QVBoxLayout(parent)
    upload_card = QWidget(parent)
    layout.addWidget(upload_card)
    edit_button = QPushButton("编辑工作台", parent)
    layout.addWidget(edit_button)
    parent.show()
    started, release = Event(), Event()
    heartbeat = []

    def upload(_selection, _progress, cancel):
        started.set()
        if not cancel.wait(5) or not release.wait(5):
            raise TimeoutError("测试未取消或释放后台任务")
        return UploadReceipt(0, 0)

    timer = QTimer()
    timer.setInterval(10)
    timer.timeout.connect(lambda: heartbeat.append(get_ident()))
    timer.start()
    subject = _dialog(parent=upload_card, upload=upload)
    subject.show()
    try:
        for _ in range(200):
            QTest.qWait(5)
            if subject._worker is None:
                break
        assert subject._upload_button.isEnabled()
        subject._upload_button.click()
        for _ in range(100):
            QTest.qWait(5)
            if started.is_set() and len(heartbeat) >= 5:
                break
        assert subject.windowModality() == Qt.WindowModality.WindowModal
        assert QApplication.activeModalWidget() is subject
        assert started.is_set() and len(heartbeat) >= 5
        QTest.mouseClick(subject._cancel, Qt.MouseButton.LeftButton)
        assert subject._cancel_event.is_set()
        assert "正在取消" in subject._transfer.status.text()
        assert not subject._cancel.isEnabled()
        assert QApplication.activeModalWidget() is subject
    finally:
        subject._cancel_event.set()
        release.set()
        for _ in range(200):
            QTest.qWait(5)
            if subject._worker is None:
                break
        timer.stop()
        assert subject._worker is None
        subject.close()
        qapp.processEvents()
        assert QApplication.activeModalWidget() is not subject
        edits = []
        edit_button.clicked.connect(lambda: edits.append(True))
        QTest.mouseClick(edit_button, Qt.MouseButton.LeftButton)
        assert edits == [True]
        parent.close()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
