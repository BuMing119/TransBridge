"""Use real project revisions, uploads and download receipts with simulated ParaTranz files."""

from dataclasses import replace
import json
from types import SimpleNamespace

import pytest

from tests.ui.fixtures.source_project import load_source, project as project_fixture
from tests.ui.operations.test_categorized_upload_bridge import _Remote
from transbridge.application.io.paratranz_mapping import paratranz_record_from_entry
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.tasks import CancellationToken
from transbridge.desktop_actions import transfer
from transbridge.desktop_actions.execution.types import ExecutionContext
from transbridge.paratranz import batch_download_snapshot
from transbridge.paratranz.service import ParaTranzService

project = project_fixture


class _DownloadFiles:
    def __init__(self, path, entry):
        self.path = path
        self.entry = entry
        self.calls = []
        self.on_read = None

    def inventory(self, project_id):
        self.calls.append(("inventory", project_id))
        return {self.path: 1}

    def get_file_translation(self, project_id, file_id):
        self.calls.append(("file", project_id, file_id))
        if self.on_read:
            self.on_read()
        return [dict(paratranz_record_from_entry(self.entry), id=1, translation="共享流程译文", stage=1)]

    def close(self):
        pass


@pytest.fixture
def download(project, monkeypatch):
    entry = load_source(project)
    source = project.ctx.project_commands.file_sources_catalog(project.request).value[0]
    files = _DownloadFiles(source.label + "/任务/对话_[Discerning the Transmundane].json", entry)
    monkeypatch.setattr(batch_download_snapshot, "FilePublicationGateway", lambda _config: files)
    monkeypatch.setattr(
        ParaTranzService,
        "from_config",
        lambda _config: SimpleNamespace(list_projects=lambda **_: [SimpleNamespace(project_id=7)], close=lambda: None),
    )
    return SimpleNamespace(project=project, entry=entry, source=source, files=files)


class _Run:
    def __init__(self, app):
        self.app = app
        self.project_id, self.variant_id = app.active_version_identity
        self.token = CancellationToken()
        self.preview = None
        self.messages = []

    def execution(self):
        request = replace(
            self.app.runtime_context,
            owner_id="workbench",
            session_id="workbench-test-grant",
            project_id=self.project_id,
            variant_id=self.variant_id,
        )
        ctx = ExecutionContext(app_context=self.app, request_context=request)
        ctx.cancellation_token = self.token
        return ctx

    def progress(self, text):
        self.messages.append(text)

    def check(self):
        if self.token.is_cancelled:
            raise TaskError("CANCELLED", "任务已取消")

    def require_editable(self, *_):
        self.check()

    def commit(self, operation):
        self.check()
        return operation()

    def previous(self, task_id, action):
        if not self.preview or task_id != "preview" or self.preview[0] != action:
            raise TaskError("TASK_NOT_FOUND", "无预览")
        return self.preview[1]

    def consume(self, task_id, action):
        value = self.previous(task_id, action)
        self.preview = None
        return value

    def prepare(self, name, **params):
        action = "paratranz." + name
        result = transfer.execute(self, action, params)
        self.preview = (action, result)
        return result.data

    def confirm(self, name, **params):
        args = {"preview_task_id": "preview", "confirmed": True, **params}
        return transfer.execute(self, "paratranz." + name, args).data


@pytest.fixture
def client(download, monkeypatch):
    remote = _Remote()
    monkeypatch.setattr("transbridge.paratranz.project_upload.ProjectUploadGateway", remote.gateway)
    return _Run(download.project.ctx), remote


def test_compare_and_publish_only_confirmed_whole_files(client):
    run, remote = client
    preview = run.prepare("compare_files", mode="orig_only", project_id=42, categorized=True)
    assert preview["project_id"] == 42 and not remote.writes
    (file,) = preview["files"]
    keys = [file["file_key"]]
    with pytest.raises(TaskError, match="确认"):
        run.confirm("upload", file_keys=keys, confirmed=False)
    with pytest.raises(TaskError, match="已比较"):
        run.confirm("upload", file_keys=["other"])
    assert not remote.writes
    receipt = run.confirm("upload", file_keys=keys)
    assert receipt["success"] and receipt["success_count"] == 1
    assert receipt["files"][0]["path"] == file["path"]
    with pytest.raises(TaskError, match="预览"):
        run.confirm("upload", file_keys=keys)
    assert len(remote.writes) == 1


@pytest.mark.parametrize("change", ["account", "entry", "remote"])
def test_preview_does_not_authorize_another_target_or_changed_file(client, download, change):
    run, remote = client
    preview = run.prepare("compare_files", mode="both", project_id=42)
    (file,) = preview["files"]
    if change == "account":
        run.app.config.credential_generation = object()
    elif change == "entry":
        response = run.app.project_commands.update_entry(
            download.entry.identity, download.project.request, translation="本地手改", stage=1
        )
        assert response.is_success
    else:
        remote.create_file(42, file["path"], [download.entry])
        remote.writes.clear()
    with pytest.raises(TaskError, match="变化") as caught:
        run.confirm("upload", file_keys=[file["file_key"]])
    assert caught.value.code == ("ACCOUNT_CHANGED" if change == "account" else "PREVIEW_STALE")
    assert "失效" in caught.value.message and "请" not in caught.value.message
    assert not remote.writes


@pytest.mark.parametrize("change", ["file_id", "text", "none"])
def test_force_upload_checks_remote_identity_and_translation_even_when_counts_match(client, download, change):
    run, remote = client
    response = run.app.project_commands.update_entry(
        download.entry.identity, download.project.request, translation="本地新译文", stage=1
    )
    assert response.is_success
    path = run.prepare("compare_files", mode="trans_force", project_id=42)["files"][0]["path"]
    entry = replace(download.entry, translation="远端旧译文", stage=1)
    original = remote.create_file(42, path, [entry])
    preview = run.prepare("compare_files", mode="trans_force", project_id=42)
    (file,) = preview["files"]
    assert file["translations"] == 1 and "远端旧译文" not in repr(preview)
    if change == "file_id":
        remote.files.clear()
        remote.create_file(42, path, [entry])
    elif change == "text":
        changed = replace(original.entries[0], translation="远端他人新译文")
        remote.files[original.file_id] = replace(original, entries=(changed,))
    remote.writes.clear()
    keys = [file["file_key"]]
    if change == "file_id":
        with pytest.raises(TaskError, match="身份已变化"):
            run.confirm("upload", file_keys=keys)
    else:
        receipt = run.confirm("upload", file_keys=keys)
        if change == "none":
            assert receipt["success"] and remote.files[original.file_id].entries[0].translation == "本地新译文"
            return
        assert not receipt["success"] and "词条已变化" in receipt["files"][0]["message"]
        assert remote.files[original.file_id].entries[0].translation == "远端他人新译文"
    assert not remote.writes


def test_partial_upload_does_not_silently_repeat_uncertain_step_or_expose_token(client, monkeypatch):
    run, remote = client
    run.app.config.token = "synthetic-echo-canary"

    def fail(*args, **kwargs):
        raise TimeoutError(run.app.config.token)

    monkeypatch.setattr(remote, "translate", fail)
    preview = run.prepare("compare_files", mode="both", project_id=42)
    keys = [file["file_key"] for file in preview["files"]]
    receipt = run.confirm("upload", file_keys=keys)
    assert not receipt["success"] and receipt["partial"] and receipt["error_code"] == "OUTCOME_UNKNOWN"
    assert receipt["files"][0]["source_applied"] and receipt["files"][0]["status"] == "uncertain"
    assert len(remote.writes) == 1
    assert run.app.config.token not in json.dumps([preview, receipt, run.messages])


def test_download_previews_locally_then_saves_with_launch_owner(client, download):
    run, _remote = client
    preview = run.prepare("preview_download", project_id=7)
    assert preview["source_ids"] == [download.source.source_id] and preview["saves_variant"]
    with pytest.raises(TaskError, match="确认"):
        run.confirm("download", confirmed=False)
    assert not download.files.calls and not run.app.collection.get(download.entry.identity).translation
    receipt = run.confirm("download")
    assert receipt["updated_count"] == 1 and not receipt["partial"]
    assert run.app.collection.get(download.entry.identity).translation == "共享流程译文"
    services = download.project.services
    active = services.project_lifecycle.active
    assert not active.dirty
    assert services.variants.read_snapshot(active.formal_variant_ref) == active.variant.snapshot().to_dto()
    store = run.app.task_store.recovery(owner_id="workbench", session_id="workbench-test-grant")
    record = store.load(receipt["result_id"])
    assert record["entrypoint"] == record["owner_id"] == "workbench"
    assert (record["origin"], record["mode"], record["state"]) == ("workbench", "download", "completed")
    assert record["candidate_rows"][0]["text"] == "共享流程译文"
    assert not run.app.task_store.recovery(owner_id="workbench", session_id="other").contains(receipt["result_id"])


def test_download_preserves_concurrent_edits(client, download):
    run, _remote = client
    run.prepare("preview_download", project_id=7)

    def edit():
        response = run.app.project_commands.update_entry(
            download.entry.identity, download.project.request, translation="下载期间手改", stage=1
        )
        assert response.is_success

    download.files.on_read = edit
    receipt = run.confirm("download")
    assert receipt["updated_count"] == 0 and receipt["unchanged_count"] == 1
    assert run.app.collection.get(download.entry.identity).translation == "下载期间手改"


def test_download_cancellation_before_publication(client, download):
    run, _remote = client
    run.prepare("preview_download", project_id=7)
    download.files.on_read = lambda: run.token._cancel("cancelled")
    with pytest.raises(TaskError, match="已取消"):
        run.confirm("download")
    assert not run.app.collection.get(download.entry.identity).translation
