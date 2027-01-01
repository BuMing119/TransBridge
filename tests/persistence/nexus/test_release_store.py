"""Use real private SQLite databases and synthetic plans; never access a live account."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import sqlite3
from threading import Barrier

import pytest

from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError, Selection
from transbridge.application.nexus.fomod import FomodCoverage, FomodSummary
from transbridge.application.nexus.journal import JournalError, ReleaseConflict, ReleaseIntent
from transbridge.application.nexus.release_plan import (
    ReleaseArchive,
    ReleaseMetadata,
    ReleasePlan,
    ReleaseScope,
    confirm,
)
from transbridge.persistence.nexus import ReleaseStore


def _intent(*, file_id="chain", account_id=7, version="1.1", name="Patch", extras=False, project_id="project"):
    page = ModPage(123, "mod", "汉化", description="旧正文", can_publish=True)
    if file_id:
        file = ModFile("mod", file_id, name)
        older = FileVersion(file_id, "original", "1.0", "1", "321")
        selection = Selection(page, file, (older,), older, (file,))
    else:
        selection = Selection(page)
    plan = ReleasePlan(
        NexusAccount(account_id, "user"),
        selection,
        ReleaseArchive("中文.zip", 100, "a" * 64, ("Test.esp",)),
        ReleaseMetadata(name, version, changelog="日志" if extras else "", page_description="正文" if extras else None),
        ReleaseScope(
            generation=3,
            project_id=project_id,
            project_revision=3,
            translation_version="A",
            scheme_id="scheme",
            source_ids=("source",),
            source_evidence=(("source", "revision"),),
            adapted_versions=(("source", "file-version"),),
            scheme_revision="5",
            variant_revision=8,
        )
        if project_id
        else ReleaseScope(),
    )
    return ReleaseIntent.from_plan(confirm(plan, accepted=True))


def _uploaded(store: ReleaseStore, intent: ReleaseIntent, run_id="first"):
    release_id = store.reserve(intent, run_id).release_id
    store.begin(release_id, "upload", run_id=run_id)
    store.note_upload(release_id, "session", run_id=run_id)
    store.finish(release_id, "upload", "done", run_id=run_id)
    return release_id


def _published(store, intent):
    release_id = _uploaded(store, intent)
    store.begin(release_id, "file", run_id="first")
    store.note_file(release_id, "chain", run_id="first")
    return store.finish(release_id, "file", "done", run_id="first", file_id="chain", version_id="new-version")


def test_read_only_history_is_lazy_and_scoped(tmp_path):
    store = ReleaseStore(tmp_path / "new" / "records.sqlite3")
    assert store.list_records(7) == store.by_run(7, "batch") == ()
    assert store.find_duplicate(_intent()) is None
    assert not store.path.parent.exists()
    a = store.reserve(_intent(), "batch")
    b = store.reserve(_intent(file_id="other", project_id=None), "batch")
    assert store.list_records(7, project_id="project") == (a,)
    assert store.list_records(7) == (b, a)
    assert store.by_run(7, "batch") == (a, b)
    assert store.list_records(8) == store.by_run(8, "batch") == ()
    with pytest.raises(NexusError, match="其他账号"):
        store.find_duplicate(_intent(account_id=8))


def test_unknown_database_cannot_be_reinitialized_or_silently_discarded(tmp_path):
    store = ReleaseStore(tmp_path / "existing.sqlite3")
    with sqlite3.connect(store.path) as db:
        db.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
    db.close()
    before = store.path.read_bytes()
    with pytest.raises(JournalError, match="当前版本无法打开"):
        store.list_records(7)
    with pytest.raises(JournalError, match="当前版本无法打开"):
        store.reserve(_intent(), "one")
    assert store.path.read_bytes() == before


def test_modified_confirmation_is_not_saved_or_replayed(tmp_path):
    store = ReleaseStore(tmp_path / "release.sqlite3")
    plan = _intent().plan()
    edited = replace(plan, metadata=replace(plan.metadata, version="2.0"))
    with pytest.raises(NexusError, match="确认"):
        store.reserve(ReleaseIntent.from_plan(edited), "one")
    assert not store.path.exists()
    original = store.reserve(ReleaseIntent.from_plan(plan), "one")
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE releases SET intent = replace(intent, '1.1', '2.0')")
    db.close()
    with pytest.raises(JournalError, match="无法读写本机发布记录.*先到官网查看"):
        store.resume(original.release_id, previous_run_id="one", run_id="two")


def test_ordinary_release_keeps_pre_fomod_record_and_confirmation(tmp_path):
    store = ReleaseStore(tmp_path / "records.sqlite3")
    intent = _intent(project_id=None)
    record = store.reserve(intent, "first")
    with sqlite3.connect(store.path) as db:
        payload = json.loads(db.execute("SELECT intent FROM releases").fetchone()[0])
    db.close()
    assert "fomod" not in payload["archive"]
    # Captured from this fixture before the optional review summary was introduced.
    assert payload["confirmed_digest"] == "0c910edd88bce2c6937cb5d2c8dbf598839ab850e8f645544d32ca48d2025d80"
    assert ReleaseStore(store.path).get(record.release_id).intent == intent


@pytest.mark.parametrize("change", ["remove", "modify", "invalid"])
def test_fomod_review_survives_restart_but_cannot_be_edited_or_removed(tmp_path, change):
    store = ReleaseStore(tmp_path / "records.sqlite3")
    original = _intent(project_id=None).plan()
    summary = FomodSummary(
        "all", FomodCoverage(5, 1, 1, 3, 1), FomodCoverage(1, 1, 0, 0, 0), ("请先安装原版 Mod。",), partial=True
    )
    plan = confirm(replace(original, archive=replace(original.archive, fomod=summary)), accepted=True)
    release_id = _uploaded(store, ReleaseIntent.from_plan(plan))
    reopened = ReleaseStore(store.path)
    assert reopened.get(release_id).intent.plan() == plan
    assert reopened.list_records(7, project_id="project") == ()
    with sqlite3.connect(store.path) as db:
        payload = json.loads(db.execute("SELECT intent FROM releases").fetchone()[0])
        if change == "remove":
            del payload["archive"]["fomod"]
        elif change == "modify":
            payload["archive"]["fomod"]["partial"] = False
        else:
            payload["archive"]["fomod"]["notices"] = ["unexpected text"]
        db.execute("UPDATE releases SET intent = ?", (json.dumps(payload),))
    db.close()
    with pytest.raises(JournalError, match="无法读写本机发布记录"):
        reopened.get(release_id)


def test_ordinary_mod_names_ending_in_sk_do_not_match_standalone_secret_prefix(tmp_path):
    store = ReleaseStore(tmp_path / "records.sqlite3")
    original = _intent(name="Mask-DragonPriest").plan()
    archive = replace(original.archive, path="Mask-DragonPriest.zip", members=("Mask-DragonPriest.esp",))
    plan = confirm(replace(original, archive=archive), accepted=True)
    record = store.reserve(ReleaseIntent.from_plan(plan), "task-12345678")
    assert store.get(record.release_id).intent.plan() == plan


def test_two_fresh_connections_cannot_reserve_same_destination(tmp_path):
    path = tmp_path / "release.sqlite3"
    gate = Barrier(2)

    def reserve(run_id):
        store = ReleaseStore(path)
        intent = _intent()
        gate.wait(timeout=10)
        try:
            return store.reserve(intent, run_id).release_id, True
        except ReleaseConflict as exc:
            return exc.release_id, False

    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = tuple(pool.map(reserve, ("one", "two")))
    assert left[0] == right[0]
    assert left[1] != right[1]
    assert len(ReleaseStore(path).list_records(7)) == 1


def test_live_execution_lease_blocks_manual_decision_in_another_window(tmp_path):
    store = ReleaseStore(tmp_path / "release.sqlite3")
    release_id = store.reserve(_intent(), "one").release_id

    def lock():
        with ReleaseStore(store.path).execution(release_id):
            return True

    with ThreadPoolExecutor(max_workers=1) as pool:
        with store.execution(release_id):
            with pytest.raises(ReleaseConflict):
                pool.submit(lock).result()
        assert pool.submit(lock).result()


def test_page_change_serializes_other_chains_and_creation_aliases_actual_chain(tmp_path):
    store = ReleaseStore(tmp_path / "release.sqlite3")
    pending = store.reserve(_intent(file_id=None, extras=True), "one")
    assert store.find_duplicate(_intent(file_id="different")) == pending
    store.finish(pending.release_id, "upload", "cancelled", run_id="one")
    new = store.reserve(_intent(file_id=None), "two")
    assert store.find_duplicate(_intent(file_id=None, name="PATCH")) == new
    assert store.find_duplicate(_intent()) is None
    store.finish(new.release_id, "upload", "cancelled", run_id="two")
    complete = _published(store, _intent(file_id=None))
    assert complete.status == "done"
    assert store.find_duplicate(_intent()) == complete
    assert store.find_duplicate(_intent(version="1.2")) is None
    assert store.find_duplicate(_intent(file_id=None)) == complete
    with pytest.raises(ReleaseConflict):
        store.resume(new.release_id, previous_run_id="two", run_id="later")


def test_restart_requires_positive_evidence_and_preserves_receipts(tmp_path):
    store = ReleaseStore(tmp_path / "release.sqlite3")
    intent = _intent()
    release_id = _uploaded(store, intent)
    store.begin(release_id, "file", run_id="first")
    store.note_file(release_id, "chain", run_id="first", game_scoped_id="321")
    store = ReleaseStore(store.path)
    record = store.get(release_id)
    assert record.status == "unknown"
    assert record.upload_id == "session"
    assert record.intent == intent
    assert record.intent.plan().scope.adapted_versions == (("source", "file-version"),)
    assert record.intent.plan().scope.variant_revision == 8
    assert record.intent.plan().scope.scheme_revision == "5"
    assert store.find_duplicate(_intent(version="2.0")) == record
    with pytest.raises(ReleaseConflict, match="刷新查看结果.*避免重复发布"):
        store.resume(release_id, previous_run_id="first", run_id="replay")
    with pytest.raises(NexusError, match="可能已提交.*手动核对"):
        store.reconcile(release_id, "file", "failed", previous_run_id="first", run_id="verify")
    with pytest.raises(NexusError):
        store.reconcile(release_id, "file", "done", previous_run_id="first", run_id="verify", file_id="other")
    with pytest.raises(NexusError, match="文件编号或版本编号"):
        store.reconcile(release_id, "file", "done", previous_run_id="first", run_id="verify")
    result = store.reconcile(release_id, "file", "done", previous_run_id="first", run_id="verify", version_id="654")
    assert result.status == "done"
    assert (result.file_id, result.version_id, result.game_scoped_id) == ("chain", "654", "321")
    assert store.by_run(7, "first") == store.by_run(7, "verify") == (result,)
    with pytest.raises(ReleaseConflict):
        store.finish(release_id, "file", "failed", run_id="first")


def test_only_retry_confirmed_unsent_step_and_keep_manual_audit(tmp_path):
    store = ReleaseStore(tmp_path / "records.sqlite3")
    original = _published(store, _intent(extras=True))
    release_id = original.release_id
    store.begin(release_id, "changelog", run_id="first", previous_entries=("原有",))
    store.finish(release_id, "changelog", "unknown", run_id="first")
    with pytest.raises(ReleaseConflict):
        store.begin(release_id, "page", run_id="first")
    with pytest.raises(ReleaseConflict):
        store.begin(release_id, "changelog", run_id="first", previous_entries=())
    with pytest.raises(NexusError):
        store.reconcile(
            release_id,
            "changelog",
            "failed",
            run_id="verify",
            previous_run_id="first",
            operator_id=8,
            detail="错误账号",
        )
    result = store.reconcile(
        release_id, "changelog", "failed", run_id="verify", previous_run_id="first", operator_id=7, detail="官网未追加"
    )
    assert result.status == "partial"
    assert result.previous_entries == ("原有",)
    assert result.version_id == "new-version"
    with pytest.raises(ReleaseConflict):
        store.begin(release_id, "changelog", run_id="verify", previous_entries=())
    store.resume(release_id, previous_run_id="verify", run_id="retry")
    store.begin(release_id, "changelog", run_id="retry", previous_entries=("原有",))
    with pytest.raises(ReleaseConflict):
        store.reconcile(release_id, "changelog", "done", previous_run_id="first", run_id="stale")
    store.finish(release_id, "changelog", "done", run_id="retry")
    store.begin(release_id, "page", run_id="retry")
    done = store.finish(release_id, "page", "done", run_id="retry")
    assert done.status == "done"
    decisions = [event for event in store.events(release_id) if event.operator_id is not None]
    assert len(decisions) == 1
    event = decisions[0]
    assert (event.operator_id, event.run_id, event.detail, event.version_id) == (
        7,
        "verify",
        "官网未追加",
        "new-version",
    )
    assert event.created_at >= original.created_at


def test_event_failure_rolls_back_progress_without_unlocking(tmp_path):
    store = ReleaseStore(tmp_path / "release.sqlite3")
    release_id = _uploaded(store, _intent())
    store.begin(release_id, "file", run_id="first")
    store.note_file(release_id, "chain", run_id="first", version_id="new")
    with sqlite3.connect(store.path) as db:
        db.execute("CREATE TRIGGER broken BEFORE INSERT ON events BEGIN SELECT RAISE(FAIL,'disk full'); END")
    db.close()
    with pytest.raises(JournalError) as info:
        store.finish(release_id, "file", "done", run_id="first")
    assert isinstance(info.value.__cause__, sqlite3.Error)
    record = store.get(release_id)
    assert record.state("file") == "sending"
    assert record.version_id == "new"
    assert store.find_duplicate(_intent()) == record


@pytest.mark.parametrize(
    "secret",
    [
        "apikey: synthetic-private",
        "sk-synthetic-private",
        "疑似sk-synthetic-private",
        "API Key：synthetic-private",
        "授权key=synthetic-private",
        "https%253A%252F%252Ftest.nexus-cdn.com%252Fx%253Fkey%253Dsynthetic-private%2526expires%253D17303",
        "Bearer synthetic-private",
        "https://files.test/path?X-Amz-Signature=synthetic-private",
        "https://files.test/path?key=synthetic-private&expires=123",
    ],
)
def test_never_persist_authorization_in_preview_receipt_or_audit(tmp_path, secret):
    store = ReleaseStore(tmp_path / "release.sqlite3")
    original = _intent().plan()
    changed = replace(original.selection, page=replace(original.selection.page, description=secret))
    hostile = confirm(replace(original, selection=changed), accepted=True)
    with pytest.raises(NexusError):
        store.reserve(ReleaseIntent.from_plan(hostile), "first")
    assert not store.path.exists()
    release_id = store.reserve(_intent(), "first").release_id
    store.begin(release_id, "upload", run_id="first")
    with pytest.raises(NexusError):
        store.note_upload(release_id, secret, run_id="first")
    store.finish(release_id, "upload", "unknown", run_id="first", detail=secret)
    with pytest.raises(NexusError):
        store.reconcile(
            release_id, "upload", "failed", run_id="verify", previous_run_id="first", operator_id=7, detail=secret
        )
    assert "synthetic-private" not in repr(store.events(release_id))
    assert b"synthetic-private" not in store.path.read_bytes()
