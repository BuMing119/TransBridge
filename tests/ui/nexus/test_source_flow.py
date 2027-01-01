from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

from PyQt6.QtCore import QMimeData, QPointF, Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QDropEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QComboBox, QDialog, QFileDialog, QPushButton, QWidget
import pytest

from transbridge.application.contracts import OperationResult, RequestContext
from transbridge.application.io import FormatId
from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusError, Selection
from transbridge.application.nexus.downloads import WebDownloadRequired
from transbridge.application.projects.nexus_binding import NexusProjectBinding, NexusTrack
from transbridge.application.projects.source_update_models import (
    BatchSourceUpdatePreview,
    SourceUpdateDifference,
    SourceUpdateTarget,
)
from transbridge.ui.coordinators.source_update_coordinator import SourceUpdateCoordinator
from transbridge.ui.nexus.source_dialog import SourcePackageDialog
from transbridge.ui.nexus.source_flow import start_source_update
from transbridge.ui.shell.action_catalog import IntentId

_TRACK = NexusTrack(42, "m1", "f1", ("first", "second"))
_VERSION = FileVersion("f1", "v2", "1.7.3", game_scoped_id="344")
_SELECTION = Selection(ModPage(42, "m1", "原版"), ModFile("m1", "f1", "主文件"), (_VERSION,), _VERSION)


class _Jobs:
    def __init__(self):
        self.pending = []

    def submit(self, title, work, done, failed):
        self.pending.append((work, done, failed))
        return lambda: failed("已取消")

    def finish(self):
        work, done, failed = self.pending.pop(0)
        try:
            result = work(lambda: False, lambda *_: None)
        except NexusError as exc:
            failed(str(exc))
        else:
            done(result)


def _archive(path: Path, *members: str):
    with ZipFile(path, "w") as archive:
        for member in members:
            archive.writestr(member, b"plugin")
    return path


@pytest.fixture
def flow(tmp_path):
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    events = []
    signals = SimpleNamespace(connect=lambda slot: None)
    host.context = SimpleNamespace(
        active_project_id="local",
        project_name="测试工程",
        active_version_identity=("local", "zh"),
        nexus_binding=NexusProjectBinding((_TRACK,)),
        project_open_generation=3,
        project_view_failed=False,
        project_opening=False,
        project_editability_changed=signals,
        variant_changed=signals,
        nexus_binding_changed=signals,
        navigate_to=SimpleNamespace(emit=events.append),
    )
    host.runtime_context = RequestContext("window", project_id="local", variant_id="zh")
    host.show_message = events.append
    host.dispatch_intent = events.append
    sources = tuple(SourceUpdateTarget(key, f"{key}.esp", FormatId.PLUGIN_SSE, key) for key in _TRACK.source_ids)

    def prepare(path, pairs, context, *, nexus_adaptation):
        events.append(("prepare", pairs, nexus_adaptation))
        differences = tuple(SourceUpdateDifference(key, "old", path, 1, 2, 3, 4, 5, 6) for key, path in pairs)
        return OperationResult.completed(BatchSourceUpdatePreview("token", 3, differences, nexus_adaptation))

    def commit(token, context):
        events.append(("commit", token))
        return OperationResult.completed(SimpleNamespace(backup_path="backup", active_token="published"))

    service = SimpleNamespace(
        active_project_path=lambda _: "local.db",
        list_sources=lambda *_: OperationResult.completed(sources),
        prepare_batch=prepare,
        commit=commit,
        discard=lambda token, _: events.append(("discard", token)),
    )
    host.app_runtime = SimpleNamespace(
        use_cases=SimpleNamespace(names=lambda: ("project_source_updates",), resolve=lambda _: service)
    )

    def dispatch(operation, **kwargs):
        kwargs["on_result"](operation())
        return True

    def save(*, on_finished):
        events.append("save")
        on_finished(True)
        return True

    host.start_foreground_task = dispatch
    host.save_current_project_async = save
    host.project_coordinator = SimpleNamespace(
        refresh_committed_sources=lambda token, context, *, view_token, on_finished: on_finished(True)
    )
    host.source_update_coordinator = SourceUpdateCoordinator(host)
    config = SimpleNamespace(
        account=object(),
        preferences=SimpleNamespace(download_dir=str(tmp_path)),
        generation=2,
        is_current=lambda expected: config.generation == expected,
        subscribe=lambda slot: lambda: None,
    )
    downloader = SimpleNamespace()
    catalog = SimpleNamespace(
        lookup=lambda _, *, verify_owner: _SELECTION.page if not verify_owner else None,
        files=lambda _: (_SELECTION.file,),
        versions=lambda _: (_VERSION,),
    )
    jobs = _Jobs()

    def start(selection=_SELECTION, *, file_id=None):
        start_source_update(
            host,
            config=config,
            catalog=lambda: catalog,
            downloader=lambda: downloader,
            selection=selection,
            jobs=jobs,
            on_migrated=lambda *args: events.append(("migrated", *args)),
            file_id=file_id,
        )
        return next((d for d in host.findChildren(SourcePackageDialog) if d.isVisible()), None)

    yield SimpleNamespace(
        start=start,
        events=events,
        jobs=jobs,
        downloader=downloader,
        config=config,
        host=host,
        archive=_archive(tmp_path / "原版.zip", "data/first.esp", "data/second.esp"),
    )
    for dialog in host.findChildren(QDialog):
        dialog.reject()
    host.close()
    host.deleteLater()
    app.processEvents()


def _drop(dialog, path):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(path))])
    event = QDropEvent(
        QPointF(), Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    )
    dialog.dropEvent(event)
    return event.isAccepted()


def _prepare(flow, dialog):
    assert _drop(dialog, flow.archive)
    flow.jobs.finish()
    assert not dialog.primary.isEnabled()
    dialog.pairs.confirm.click()
    dialog.primary.click()
    flow.jobs.finish()


def test_drop_preview_back_and_commit_then_explicit_action(flow):
    dialog = flow.start()
    dialog.resize(430, 410)
    QApplication.processEvents()
    assert dialog.width() <= 430
    assert dialog.primary.isHidden() and dialog.download.isVisible() and dialog.local.isVisible()
    assert dialog.title.text() == "选择版本"
    assert not _drop(dialog, "wrong.txt")
    _prepare(flow, dialog)
    save, (_, pairs, adaptation) = flow.events
    assert save == "save"
    assert adaptation.version_id == "v2" and adaptation.source_ids == ("first", "second")
    assert [(key, Path(path).read_bytes()) for key, path in pairs] == [("first", b"plugin"), ("second", b"plugin")]
    assert "全部 3 个翻译版本" in dialog.preview_page.summary.text()
    assert "未变 6" in dialog.preview_page.other.text()
    assert dialog.preview_page.counts["added"].text() == "2"
    assert dialog.preview_page.counts["changed"].text() == "8"
    assert dialog.title.text() == "确认更新" and not dialog.local.isVisible()
    assert len(dialog.preview_page.findChildren(QPushButton)) == 2
    dialog.back.click()
    assert dialog.title.text() == "核对文件"
    assert flow.events[-1] == ("discard", "token")
    assert dialog.primary.isEnabled()
    dialog.primary.click()
    flow.jobs.finish()
    dialog.primary.click()
    assert flow.events[-3] == ("commit", "token")
    assert flow.events[-1][:3] == ("migrated", "local", ("first", "second"))
    assert not any(isinstance(event, IntentId) for event in flow.events)
    result = next(d for d in flow.host.findChildren(QDialog) if d.isVisible())
    menu = next(b.menu() for b in result.findChildren(QPushButton) if b.menu())
    assert [a.text() for a in menu.actions()] == ["词典与历史搜索…", "AI 翻译…", "ParaTranz 管理", "发布中心"]
    next(a for a in menu.actions() if a.text() == "发布中心").trigger()
    assert flow.events[-1] == IntentId.NEXUS_RELEASE


def test_missing_second_plugin_and_ambiguous_installer_require_correction(flow, tmp_path):
    dialog = flow.start()
    assert _drop(dialog, _archive(tmp_path / "missing.zip", "first.esp"))
    flow.jobs.finish()
    assert "缺失" in dialog.feedback.text() and not dialog.primary.isEnabled()
    ambiguous = _archive(tmp_path / "choice.zip", "a/first.esp", "b/first.esp", "second.esp")
    assert _drop(dialog, ambiguous)
    flow.jobs.finish()
    first, _ = dialog.pairs.findChildren(QComboBox)
    assert first.currentData() is None
    dialog.pairs.confirm.click()
    assert not dialog.primary.isEnabled()
    first.setCurrentIndex(2)
    assert not dialog.pairs.confirm.isChecked()
    dialog.pairs.confirm.click()
    assert dialog.primary.isEnabled()
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert not flow.events and not dialog.isVisible()


@pytest.mark.parametrize("stale", ["account", "variant", "reopen", "binding"])
def test_changed_origin_discards_preview_without_advancing_adaptation(flow, stale):
    dialog = flow.start()
    _prepare(flow, dialog)
    if stale == "account":
        flow.config.generation += 1
    elif stale == "variant":
        flow.host.context.active_version_identity = ("local", "alternate")
    elif stale == "reopen":
        flow.host.context.project_open_generation += 1
    else:
        flow.host.context.nexus_binding = None
    dialog.primary.click()
    assert flow.events[-1] == ("discard", "token")
    assert not dialog.primary.isEnabled()
    assert "失效" in dialog.feedback.text()


def test_catalog_loading_web_fallback_and_save_failure(flow, monkeypatch):
    def denied(*args, **kwargs):
        raise WebDownloadRequired("需官网授权")

    flow.downloader.download = denied
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(flow.archive), ""))
    flow.host.save_current_project_async = lambda **_: False
    dialog = flow.start(None, file_id="f1")
    dialog.read.click()
    assert not dialog.local.isEnabled()
    flow.jobs.finish()
    assert not dialog.download.isEnabled()
    dialog.version.setCurrentIndex(0)
    dialog.download.click()
    flow.jobs.finish()
    assert "官网授权" in dialog.feedback.text()
    assert not opened and not dialog.primary.isEnabled()
    dialog.web.click()
    assert opened == ["https://www.nexusmods.com/skyrimspecialedition/mods/42?tab=files&file_id=344"]
    dialog.local.click()
    flow.jobs.finish()
    assert "无法自动确认" in dialog.pairs.details.text()
    dialog.pairs.confirm.click()
    dialog.primary.click()
    flow.jobs.finish()
    assert "尚未保存" in dialog.feedback.text()
    assert not flow.events


def test_direct_download_is_not_implicit_and_late_result_cannot_reopen_dialog(flow):
    downloads = []

    def receive(version, directory, **kwargs):
        downloads.append(version)
        return flow.archive

    flow.downloader.download = receive
    dialog = flow.start()
    assert not flow.jobs.pending
    dialog.download.click()
    dialog.close_button.click()
    flow.jobs.finish()
    assert downloads == [_VERSION]
    assert not flow.events and not dialog.isVisible()


def test_direct_path_reuses_preview_and_failure_to_refresh_cannot_replay_commit(flow):
    flow.downloader.download = lambda *args, **kwargs: flow.archive
    flow.host.project_coordinator.refresh_committed_sources = lambda *args, on_finished, **kwargs: on_finished(False)
    dialog = flow.start()
    assert not dialog.isModal()
    dialog.download.click()
    flow.jobs.finish()
    assert not dialog.primary.isEnabled()
    assert "手选" not in dialog.pairs.details.text()
    dialog.pairs.confirm.click()
    dialog.primary.click()
    flow.jobs.finish()
    dialog.primary.click()
    assert flow.events.count(("commit", "token")) == 1
    assert flow.events[-1][:3] == ("migrated", "local", ("first", "second"))
    assert not any(d.isVisible() for d in flow.host.findChildren(QDialog))


def test_revoking_during_loading_drops_result_and_leaves_close_available(flow):
    dialog = flow.start(None)
    dialog.read.click()
    flow.config.generation += 1
    dialog.scope_changed.emit()
    flow.jobs.finish()
    assert "已更改" in dialog.feedback.text()
    assert dialog.close_button.isEnabled() and dialog.stop.isHidden()
    assert not dialog.download.isEnabled() and not dialog.version.count()


def test_explicit_cancellation_rejects_late_download_response(flow):
    flow.downloader.download = lambda *args, **kwargs: flow.archive
    dialog = flow.start()
    dialog.download.click()
    dialog.stop.click()
    flow.jobs.finish()
    assert "已取消" in dialog.feedback.text()
    assert not dialog.pairs.isVisible() and not flow.events


def test_mismatched_page_or_chain_never_opens_pairing(flow):
    assert flow.start(replace(_SELECTION, page=replace(_SELECTION.page, mod_id="other"))) is None
    assert flow.start(None, file_id="wrong-chain") is None
    assert all("不符" in text for text in flow.events)


@pytest.mark.parametrize(
    ("missing", "action", "intent"),
    [
        ("project", "打开工程", IntentId.PROJECT_OPEN),
        ("binding", "关联原版", IntentId.NEXUS_BIND),
        ("account", "连接账号", IntentId.SETTINGS_NEXUS),
    ],
)
def test_missing_requirements_offer_explicit_repair(flow, missing, action, intent):
    if missing == "project":
        flow.host.context.active_version_identity = None
    elif missing == "binding":
        flow.host.context.nexus_binding = None
    else:
        flow.config.account = None
    messages = []
    flow.host.show_message = lambda text, **options: messages.append(options)
    assert flow.start(None) is None
    assert messages[0]["error"] and messages[0]["retry_label"] == action
    assert not flow.events and not flow.jobs.pending
    messages[0]["retry"]()
    assert flow.events == [intent]


def test_narrow_dialog_distinguishes_reuploads_and_collapses_inactive_steps(flow):
    other = replace(_VERSION, game_scoped_id="345", version_id="v3")
    selection = replace(
        _SELECTION, page=replace(_SELECTION.page, name="《冰雪》<b>长名称</b>"), versions=(_VERSION, other)
    )
    dialog = flow.start(selection)
    dialog.resize(330, 490)
    QApplication.processEvents()
    assert dialog.width() == 330
    assert dialog.selected.textFormat() == Qt.TextFormat.PlainText
    assert "344" in dialog.version.itemText(0) and "345" in dialog.version.itemText(1)
    assert not dialog.pairs.isVisible() and not dialog.preview_page.isVisible()
    assert dialog.local.geometry().top() >= dialog.download.geometry().bottom()
    dialog.version.setCurrentIndex(1)
    _prepare(flow, dialog)
    QApplication.processEvents()
    assert "345" in dialog.preview_page.title.text()
    assert not dialog.pairs.isVisible() and dialog.preview_page.isVisible()
    assert "备份" in dialog.feedback.text()
    assert dialog.preview.nexus_adaptation.version_id == "v3"
    assert dialog.primary.geometry().right() < dialog.width()
    dialog.back.click()
    dialog.back.click()
    assert dialog.pairs.mapping is None
    assert dialog.version.currentData() == other
    assert dialog.download.isVisible() and dialog.primary.isHidden()
