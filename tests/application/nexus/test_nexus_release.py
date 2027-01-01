# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offline publication acceptance tests with a real archive, journal and restart."""

from dataclasses import replace
from pathlib import Path
from zipfile import ZipFile

import pytest

from transbridge.application.nexus.catalog import Changelog
from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError, Selection
from transbridge.application.nexus.journal import JournalError, ReleaseConflict, ReleaseIntent
from transbridge.application.nexus.release import ReleaseService
from transbridge.application.nexus.release_plan import ReleaseMetadata, ReleasePlan, confirm, inspect_archive
from transbridge.application.tasks import TaskCancelled
from transbridge.persistence.nexus import ReleaseStore

ACCOUNT = NexusAccount(23, "tester")
UPLOAD = "c833ff6d-a3e4-4b9d-8459-c09d72651cdb"


class Remote:
    """Keep side effects even when a response is lost."""

    def __init__(self):
        self.page = ModPage(123, "700", "Translation", description="original", summary="old", can_publish=True)
        self.chains = {"8": ModFile("700", "8", "Patch")}
        self.rows = {"8": (FileVersion("8", "100", "1.0"),)}
        self.entries = ("first",)
        self.writes = []
        self.lost = ""
        self.denied = ""
        self.uploaded = b""
        self.state = "available"
        self.after_upload = lambda: None
        self.after_create = lambda: None

    def files(self, mod_id):
        assert mod_id == "700"
        return tuple(self.chains.values())

    def versions(self, file_id):
        return self.rows[file_id]

    def changelogs(self, mod_id):
        assert mod_id == "700"
        return (Changelog("2.0", self.entries),)

    def refresh(self, selection):
        assert selection.page.mod_id == "700"
        versions = self.rows[selection.file.file_id] if selection.file else ()
        return replace(selection, page=self.page, files=self.files("700"), versions=versions)

    def _respond(self, step):
        if self.lost == step:
            raise NexusError("响应丢失。")

    def _request(self, step):
        self.writes.append(step)
        if self.denied == step:
            raise NexusError("无权执行此操作。", status=403)

    def upload(self, path, *, filename, on_created, progress, cancelled):
        self._request("upload")
        on_created(UPLOAD)
        assert filename == "Patch.zip"
        self.uploaded = Path(path).read_bytes()
        self.after_upload()
        self._respond("upload")
        return UPLOAD

    def upload_state(self, upload_id):
        assert upload_id == UPLOAD
        return self.state

    def publish(
        self,
        upload_id,
        *,
        mod_id,
        file_id,
        name,
        version,
        category,
        description,
        archive_previous,
        sync_version,
        on_file,
    ):
        assert upload_id == UPLOAD and mod_id == self.page.mod_id
        assert self.state == "available"
        self._request("file")
        self.options = (archive_previous, sync_version)
        created = file_id is None
        if created:
            file_id = "9"
            self.chains[file_id] = ModFile(mod_id, file_id, name)
        new = FileVersion(file_id, "200", version, name=name, category=category, size_in_bytes=len(self.uploaded))
        self.rows[file_id] = (*self.rows.get(file_id, ()), new)
        if sync_version:
            self.page = replace(self.page, version=version)
        if created:
            on_file(file_id)
        self.after_create()
        self._respond("file")
        return file_id, new.version_id

    def append_changelog(self, mod_id, version, changelog):
        assert mod_id == "700" and version == "2.0"
        self._request("changelog")
        self.entries += (changelog,)
        self._respond("changelog")

    def update_page(self, mod_id, *, summary, description):
        assert mod_id == "700"
        self._request("page")
        self.page = replace(
            self.page, summary=summary or self.page.summary, description=description or self.page.description
        )
        self._respond("page")


@pytest.fixture
def remote():
    return Remote()


@pytest.fixture
def plan(tmp_path, remote):
    source = tmp_path / "中文成品.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("Example.esp", b"sample")
    selection = remote.refresh(Selection(remote.page, remote.chains["8"]))
    metadata = ReleaseMetadata(
        "Patch", "2.0", archive_previous=True, sync_version=True, changelog="second", summary="new"
    )
    return confirm(ReleasePlan(ACCOUNT, selection, inspect_archive(source), metadata), accepted=True)


def service(tmp_path, remote, *, account=ACCOUNT, current=lambda plan: True, journal=None, writes_enabled=True):
    return ReleaseService(
        account=account,
        journal=journal or ReleaseStore(tmp_path / "history.sqlite"),
        catalog=remote,
        publisher=remote,
        is_current=current,
        writes_enabled=writes_enabled,
    )


def test_suspend_writes_preserves_reconciliation_and_only_resumes_unsent_steps(tmp_path, remote, plan):
    remote.lost = "changelog"
    record = service(tmp_path, remote).publish(plan)
    assert record.status == "unknown"
    paused = service(tmp_path, remote, writes_enabled=False)
    assert paused.conflict(plan) == record
    with pytest.raises(NexusError, match="暂停"):
        paused.publish(plan)
    assert paused.verify(record.release_id).next_step.step == "page"
    with pytest.raises(NexusError, match="暂停"):
        paused.resume(record.release_id)
    assert remote.writes == ["upload", "file", "changelog"]
    assert service(tmp_path, remote).resume(record.release_id).status == "done"
    assert remote.writes == ["upload", "file", "changelog", "page"]


@pytest.mark.parametrize("step, expected", [("upload", []), ("file", ["upload"])])
def test_saved_revision_changed_while_checkpointing_is_known_unsent(tmp_path, remote, plan, step, expected):
    class ConcurrentSave(ReleaseStore):
        changed = False

        def begin(self, release_id, name, **options):
            record = super().begin(release_id, name, **options)
            self.changed = name == step
            return record

    journal = ConcurrentSave(tmp_path / "history.sqlite")

    def current(_plan):
        if journal.changed:
            raise NexusError("翻译版本已变化。")
        return True

    record = service(tmp_path, remote, current=current, journal=journal).publish(plan)
    assert record.status == "failed" and record.state(step) == "failed"
    assert "翻译版本已变化" in record.next_step.detail
    assert remote.writes == expected


def test_publish_exact_archive_and_selected_fields_only_once(tmp_path, remote, plan):
    original = Path(plan.archive.path).read_bytes()
    events = []
    client = service(tmp_path, remote)
    record = client.publish(plan, progress=lambda stage, *_: events.append(stage), run_id="run1")
    assert (record.status, record.file_id, record.version_id) == ("done", "8", "200")
    assert remote.uploaded == original
    assert remote.options == (True, True)
    assert remote.page.summary == "new" and remote.page.description == "original" and remote.page.version == "2.0"
    assert remote.entries == ("first", "second")
    assert events == ["上传汉化包", "发布汉化包", "保存更新日志", "更新汉化页面"]
    reopened = service(tmp_path, remote)
    assert reopened.conflict(replace(plan, confirmed_digest="")).release_id == record.release_id
    with pytest.raises(ReleaseConflict):
        reopened.publish(plan)
    with pytest.raises(ReleaseConflict):
        reopened.resume(record.release_id)
    assert remote.writes == ["upload", "file", "changelog", "page"]


def test_cancel_and_invalid_inputs_make_no_remote_writes(tmp_path, remote, plan):
    client = service(tmp_path, remote)
    with pytest.raises(TaskCancelled):
        client.publish(plan, cancelled=lambda: True)
    with pytest.raises(NexusError, match="尚未确认"):
        client.publish(replace(plan, confirmed_digest=""))
    with pytest.raises(NexusError, match="翻译版本.*重新预览"):
        service(tmp_path, remote, current=lambda plan: False).publish(plan)
    with pytest.raises(NexusError, match="切换回发布时使用的账号"):
        service(tmp_path, remote, account=NexusAccount(34, "other")).publish(plan)
    Path(plan.archive.path).write_bytes(b"replaced")
    with pytest.raises(NexusError, match="汉化包已变化"):
        client.publish(plan)
    assert remote.writes == []


@pytest.mark.parametrize("change", ["versions", "permission", "scope", "cancel", "processing"])
def test_rechecks_after_data_transfer_before_creating_version(tmp_path, remote, plan, change):
    def mutate():
        if change == "permission":
            remote.page = replace(remote.page, can_publish=False)
        elif change == "versions":
            remote.rows["8"] += (FileVersion("8", "101", "1.1"),)
        elif change == "processing":
            remote.state = "created"

    remote.after_upload = mutate
    client = service(tmp_path, remote, current=lambda plan: change != "scope" or not remote.uploaded)
    record = client.publish(plan, cancelled=lambda: change == "cancel" and bool(remote.uploaded))
    assert record.status == ("cancelled" if change == "cancel" else "failed")
    assert record.state("upload") == "done"
    if change == "processing":
        assert "还在处理汉化包，尚未发布" in record.next_step.detail
    assert not record.version_id
    assert remote.writes == ["upload"]


def test_recover_delayed_upload_without_retransmitting(tmp_path, remote, plan):
    remote.lost = "upload"
    remote.state = "created"
    record = service(tmp_path, remote).publish(plan)
    assert record.upload_id == UPLOAD and record.status == "unknown"
    client = service(tmp_path, remote)
    assert client.verify(record.release_id).status == "unknown"
    with pytest.raises(ReleaseConflict):
        client.resume(record.release_id)
    remote.state = "available"
    verified = client.verify(record.release_id)
    assert verified.state("upload") == "done" and verified.state("file") == "pending"
    assert remote.writes == ["upload"]
    assert client.resume(record.release_id).status == "done"
    assert remote.writes == ["upload", "file", "changelog", "page"]


def test_lost_version_response_needs_evidence_not_a_matching_label(tmp_path, remote, plan):
    remote.lost = "file"
    record = service(tmp_path, remote).publish(plan)
    assert record.status == "unknown"
    client = service(tmp_path, remote)
    assert client.verify(record.release_id).status == "unknown"
    with pytest.raises(ReleaseConflict):
        client.resume(record.release_id)
    with pytest.raises(ReleaseConflict):
        client.publish(plan)
    with pytest.raises(ReleaseConflict):
        client.resolve(
            record.release_id,
            expected_run_id=record.run_id,
            expected_step="upload",
            submitted=False,
            detail="过期核实窗口",
        )
    with pytest.raises(NexusError):
        client.resolve(record.release_id, submitted=True, detail="错误匹配", file_id="8", version_id="100")
    with pytest.raises(NexusError):
        client.resolve(record.release_id, submitted=True, detail="错误文件", file_id="9", version_id="200")
    checked = client.resolve(record.release_id, submitted=True, detail="官网已核实", file_id="8", version_id="200")
    assert checked.state("file") == "done"
    assert remote.writes == ["upload", "file"]
    with pytest.raises(ReleaseConflict):
        client.resume(record.release_id, expected_run_id=record.run_id)
    with pytest.raises(ReleaseConflict):
        client.resume(record.release_id, expected_run_id=checked.run_id, expected_step="file")
    assert client.resume(record.release_id, expected_run_id=checked.run_id).status == "done"
    assert remote.writes == ["upload", "file", "changelog", "page"]


def test_new_chain_receipt_allows_unique_first_version_to_be_recovered(tmp_path, remote, plan):
    remote.lost = "file"
    selection = remote.refresh(Selection(remote.page))
    plan = confirm(replace(plan, selection=selection, metadata=ReleaseMetadata("Patch", "2.0")), accepted=True)
    record = service(tmp_path, remote).publish(plan)
    assert record.status == "unknown" and record.file_id == "9" and not record.version_id
    assert remote.options == (False, False)
    recovered = service(tmp_path, remote).verify(record.release_id)
    assert recovered.status == "done" and recovered.version_id == "200"
    assert remote.writes == ["upload", "file"]


@pytest.mark.parametrize("lost", ["changelog", "page"])
def test_ambiguous_additional_writes_are_read_back_and_never_resent(tmp_path, remote, plan, lost):
    remote.lost = lost
    record = service(tmp_path, remote).publish(plan)
    assert record.state("file") == "done" and record.status == "unknown"
    client = service(tmp_path, remote)
    with pytest.raises(ReleaseConflict):
        client.resume(record.release_id)
    result = client.verify(record.release_id)
    assert result.state(lost) == "done"
    if lost == "changelog":
        assert result.previous_entries == ("first",)
        assert remote.writes == ["upload", "file", "changelog"]
        result = client.resume(record.release_id)
    assert result.status == "done" and remote.entries == ("first", "second")
    assert remote.writes == ["upload", "file", "changelog", "page"]


def test_unrelated_log_changes_do_not_prove_our_append(tmp_path, remote, plan):
    remote.lost = "changelog"
    record = service(tmp_path, remote).publish(plan)
    remote.entries = ("different", "second")
    assert service(tmp_path, remote).verify(record.release_id).status == "unknown"
    assert remote.writes == ["upload", "file", "changelog"]


def test_only_failed_page_can_be_resubmitted_even_without_local_archive(tmp_path, remote, plan):
    remote.denied = "page"
    record = service(tmp_path, remote).publish(plan)
    assert record.status == "partial" and record.state("page") == "failed"
    assert record.version_id == "200" and record.state("changelog") == "done"
    Path(plan.archive.path).unlink()
    remote.denied = ""
    client = service(tmp_path, remote, current=lambda plan: False)
    assert client.resume(record.release_id).status == "done"
    assert remote.writes == ["upload", "file", "changelog", "page", "page"]


def test_prevents_overwriting_page_changed_after_file_creation(tmp_path, remote, plan):
    remote.after_create = lambda: setattr(remote, "page", replace(remote.page, summary="collaborator"))
    record = service(tmp_path, remote).publish(plan)
    assert record.status == "partial"
    assert remote.page.summary == "collaborator"
    assert "未覆盖" in record.next_step.detail
    assert remote.writes == ["upload", "file"]


def test_failed_local_commit_after_server_receipt_recovers_without_replay(tmp_path, remote, plan, monkeypatch):
    store = ReleaseStore(tmp_path / "history.sqlite")
    finish = store.finish

    def fail_commit(release_id, step, state, **kwargs):
        if step == "file":
            raise NexusError("模拟磁盘已满")
        return finish(release_id, step, state, **kwargs)

    monkeypatch.setattr(store, "finish", fail_commit)
    with pytest.raises(NexusError, match="磁盘"):
        service(tmp_path, remote, journal=store).publish(plan)
    (record,) = store.list_records(ACCOUNT.account_id)
    assert record.state("file") == "sending" and record.version_id == "200"
    assert remote.writes == ["upload", "file"]
    client = service(tmp_path, remote)
    assert client.verify(record.release_id).state("file") == "done"
    assert client.resume(record.release_id).status == "done"
    assert remote.writes == ["upload", "file", "changelog", "page"]


def test_second_window_cannot_resolve_in_flight_or_repeat_same_target(tmp_path, remote, plan):
    store = ReleaseStore(tmp_path / "history.sqlite")
    other_window = service(tmp_path, remote)

    def during_send():
        (active,) = store.list_records(ACCOUNT.account_id)
        assert active.state("file") == "sending"
        with pytest.raises(ReleaseConflict):
            other_window.resolve(active.release_id, submitted=False, detail="不可提前判定")
        with pytest.raises(ReleaseConflict):
            other_window.publish(plan)

    remote.after_create = during_send
    assert service(tmp_path, remote).publish(plan).status == "done"
    assert remote.writes == ["upload", "file", "changelog", "page"]


@pytest.mark.parametrize("reason", ["cancel", "scope"])
def test_rechecks_context_after_waiting_for_local_commit(tmp_path, remote, plan, monkeypatch, reason):
    store = ReleaseStore(tmp_path / "history.sqlite")
    begin = store.begin
    ready = True

    def wait_on_commit(release_id, step, **kwargs):
        nonlocal ready
        checkpoint = begin(release_id, step, **kwargs)
        if step == "file":
            ready = False
        return checkpoint

    monkeypatch.setattr(store, "begin", wait_on_commit)
    client = service(tmp_path, remote, journal=store, current=lambda plan: ready or reason == "cancel")
    record = client.publish(plan, cancelled=lambda: not ready and reason == "cancel")
    assert record.status == ("cancelled" if reason == "cancel" else "failed")
    assert remote.writes == ["upload"]


def test_local_upload_receipt_failure_leaves_checkpoint_without_writing_again(tmp_path, remote, plan, monkeypatch):
    store = ReleaseStore(tmp_path / "history.sqlite")

    def fail_receipt(*args, **kwargs):
        raise NexusError("模拟本地回执失败")

    monkeypatch.setattr(store, "note_upload", fail_receipt)
    with pytest.raises(JournalError, match="无法保存上传记录.*已停止上传") as caught:
        service(tmp_path, remote, journal=store).publish(plan)
    assert "模拟本地回执失败" in str(caught.value.__cause__)
    (record,) = store.list_records(ACCOUNT.account_id)
    assert record.state("upload") == "sending" and not record.upload_id
    client = service(tmp_path, remote)
    assert client.verify(record.release_id).status == "unknown"
    with pytest.raises(ReleaseConflict):
        client.resume(record.release_id)
    assert remote.writes == ["upload"]


def test_stale_pending_upload_releases_target_after_explicit_recovery(tmp_path, remote, plan):
    store = ReleaseStore(tmp_path / "history.sqlite")
    pending = store.reserve(ReleaseIntent.from_plan(plan), "crashed")
    Path(plan.archive.path).unlink()
    client = service(tmp_path, remote)
    recovered = client.resume(pending.release_id, expected_run_id="crashed")
    assert recovered.status == "failed"
    assert "不存在" in recovered.next_step.detail
    assert client.conflict(plan) is None
    assert not remote.writes


def test_sensitive_prior_log_stops_before_append_without_recording_its_contents(tmp_path, remote, plan):
    remote.entries = ("https://example.invalid/?key=zzz-secret&expires=1234",)
    record = service(tmp_path, remote).publish(plan)
    assert record.status == "partial" and record.state("changelog") == "failed"
    assert remote.writes == ["upload", "file"]
    assert b"zzz-secret" not in (tmp_path / "history.sqlite").read_bytes()


def test_new_file_receipt_must_not_identify_a_preexisting_file(tmp_path, remote, plan, monkeypatch):
    def bad_receipt(upload_id, *, on_file, **kwargs):
        remote.writes.append("file")
        on_file("8")
        return "8", "100"

    monkeypatch.setattr(remote, "publish", bad_receipt)
    selection = remote.refresh(Selection(remote.page))
    plan = confirm(replace(plan, selection=selection, metadata=ReleaseMetadata("Patch", "2.0")), accepted=True)
    client = service(tmp_path, remote)
    record = client.publish(plan)
    assert record.status == "unknown" and not record.file_id
    with pytest.raises(NexusError, match="已.*存在"):
        client.resolve(record.release_id, submitted=True, detail="错误匹配", file_id="8", version_id="100")
    assert remote.writes == ["upload", "file"]
