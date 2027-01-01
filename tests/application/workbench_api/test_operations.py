# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""The journal must survive multiple windows, duplicate delivery and lost responses."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import sqlite3
from threading import Barrier

import pytest

from transbridge.application.io.identity import EntryKey, EntryRevision, ExternalEntryRef, Provenance, SourceNamespace
from transbridge.application.io.mutation import EntrySnapshot
from transbridge.application.workbench_api.proposals import Proposal
from transbridge.application.workbench_edits import EntryEdit
from transbridge.persistence.workbench_operations import OperationStore
from transbridge.sdk.protocol import WorkbenchError


def _proposal(ref: str) -> Proposal:
    key = EntryKey(SourceNamespace("s"), "common", f"token 原文 {ref}")
    before = EntrySnapshot(
        key,
        "common",
        key.original,
        "原译文",
        0,
        "上下文",
        (ExternalEntryRef("local", "scope", ref),),
        EntryRevision(3),
        (Provenance("before", "user", "project"),),
        (("io.locator", ("a", 0)),),
        22,
    )
    return Proposal(ref, EntryEdit(before, f"token 译文 {ref}", 1), "检查术语")


def _register(store, operation_id="op", *, grant_id="g", proposals=None, **options):
    return store.register(
        grant_id=grant_id,
        operation_id=operation_id,
        project_id="p",
        variant_id="v",
        source="s",
        request=options.pop("request", {"changes": [{"ref": "a", "stage": 1}], "scope_id": "capture"}),
        proposals=(_proposal("a"), _proposal("b")) if proposals is None else proposals,
        **options,
    )


@pytest.fixture
def store(tmp_path):
    return OperationStore(tmp_path / "本机 记录" / "external.sqlite3")


def test_concurrent_retry_creates_one_request_and_keeps_canonical_values(store, caplog):
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda _: _register(OperationStore(store.path)), range(10)))
    assert sum(created for _, created in results) == 1
    expected = results[0][0]
    assert all(record == expected for record, _ in results)
    assert expected.proposals == (_proposal("a"), _proposal("b"))
    reordered = {"scope_id": "capture", "changes": [{"stage": 1, "ref": "a"}]}
    assert store.replay("g", "op", reordered) == expected
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        _register(store, request={"changes": [{"ref": "a", "stage": True}], "scope_id": "capture"})
    assert store.history("p", "v", "s") == (expected,)
    assert not store.history("p", "v2", "s")
    assert not store.history("p", "v", "s2")
    assert not store.get("another", "op")
    assert "token" not in repr(expected.public()) + caplog.text
    assert _register(store, grant_id="another")[0].project_operation_id != expected.project_operation_id


def test_approval_is_the_exact_current_subset_and_cancel_cannot_race_it(store):
    record, _ = _register(store)
    first, second = record.proposals
    for selected in ((), (first, first), (replace(second, edit=first.edit),)):
        with pytest.raises(WorkbenchError, match="ENTRY_CONFLICT"):
            store.approve(record, selected)
    changed = store.update(record, "awaiting_review", conflicts=("a 被编辑",))
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        store.approve(record, (second,))
    approved = store.approve(changed, (second,))
    assert approved.status == "committing" and not approved.after
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        store.cancel("g", "cancel", "op", {"id": "op"})
    assert not store.get("g", "cancel")
    again = store.update(approved, "awaiting_review")
    assert not again.approved
    cancelled = store.cancel("g", "cancel", "op", {"id": "op"})
    assert store.cancel("g", "cancel", "op", {"id": "op"}) == cancelled
    assert store.get("g", "op").status == "cancelled"
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        _register(store, "cancel")
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        store.approve(again, (second,))


def test_concurrent_cancel_and_approve_are_mutually_exclusive(store):
    record, _ = _register(store)
    barrier = Barrier(2, timeout=5)

    def decide(approve):
        separate = OperationStore(store.path)
        barrier.wait()
        try:
            if approve:
                return separate.approve(record, record.proposals).status
            return separate.cancel("g", "cancel", "op", {"id": "op"}).status
        except WorkbenchError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(decide, (True, False)))
    settled = store.get("g", "op")
    assert settled.status in {"committing", "cancelled"}
    assert sorted(results) == ["OPERATION_CONFLICT", settled.status]
    assert bool(settled.approved) == (settled.status == "committing")


@pytest.mark.parametrize("expire_on_lock", [True, False])
def test_expired_request_leaves_no_registration_or_cancellation(store, expire_on_lock):
    original, _ = _register(store)

    def deadline():
        expired = expire_on_lock

        def check():
            nonlocal expired
            if expired:
                raise WorkbenchError("TIMEOUT")
            expired = True

        return check

    with pytest.raises(WorkbenchError, match="TIMEOUT"):
        _register(store, "late", check=deadline())
    with pytest.raises(WorkbenchError, match="TIMEOUT"):
        store.cancel("g", "cancel", "op", {"id": "op"}, check=deadline())
    assert store.get("g", "op") == original
    assert store.get("g", "late") is None
    assert store.get("g", "cancel") is None
    assert store.history("p", "v", "s") == (original,)


def test_unknown_does_not_retry_or_claim_evidence_and_receipt_must_match(store):
    record, _ = _register(store)
    committing = store.approve(record, record.proposals)
    unknown = store.update(committing, "unknown")
    reopened = OperationStore(store.path)
    assert _register(reopened, proposals=()) == (unknown, False)
    assert not unknown.after and unknown.public()["count"] is None
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        reopened.approve(unknown, record.proposals)
    with pytest.raises(WorkbenchError, match="ENTRY_CONFLICT"):
        reopened.update(unknown, "saved", after=(_proposal("other").after,))
    staged = reopened.update(unknown, "staged")
    assert staged.after == tuple(item.after for item in record.proposals)
    failed = reopened.update(staged, "save_failed")
    superseded = reopened.update(failed, "superseded", after=staged.after[1:])
    assert superseded.public()["count"] == 2
    assert len(superseded.after) == 1
    assert store.get("g", "op") == superseded


def test_revoking_does_not_reopen_conflicts_or_rollback_committed_edits(store):
    store.revoke("unused")
    assert not store.path.exists()
    waiting, _ = _register(store)
    active, _ = _register(store, "active")
    approved = store.approve(active, active.proposals)
    done, _ = _register(store, "done")
    applied = store.update(store.approve(done, done.proposals), "staged")
    store.revoke("g")
    assert store.get("g", "op").status == "cancelled"
    assert store.get("g", "done") == applied
    assert store.update(approved, "awaiting_review").status == "cancelled"
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        store.approve(waiting, waiting.proposals)
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        _register(store, "late")


def test_only_one_inverse_can_be_settled_across_grants(store):
    original, _ = _register(store)
    options = {"undo_of": original.project_operation_id}
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        _register(store, "early", **options)
    store.update(store.approve(original, original.proposals), "staged")
    undo, _ = _register(store, "undo", **options)
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        _register(store, "duplicate", grant_id="new", **options)
    store.update(undo, "rejected")
    retry, _ = _register(store, "retry", grant_id="new", **options)
    approved = store.approve(retry, retry.proposals[:1], conflicts=("保留用户修改",))
    staged = store.update(approved, "staged")
    assert store.get("new", "retry") == staged
    assert staged.public()["count"] == staged.public()["conflict_count"] == 1
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        _register(store, "late", **options)


def test_no_op_is_replayable_but_not_in_edit_history_and_storage_fails_closed(store):
    unchanged, created = _register(store, proposals=())
    assert created and unchanged.status == "unchanged"
    assert not store.history("p", "v", "s")
    assert _register(store, proposals=()) == (unchanged, False)
    store.path.write_bytes(b"not a database")
    with pytest.raises(WorkbenchError, match="OPERATION_STORAGE") as failure:
        _register(store, "new")
    assert "token" not in str(failure.value)
    assert store.path.read_bytes() == b"not a database"


def test_empty_reads_are_lazy_and_a_foreign_database_is_never_modified(store):
    assert store.history("p", "v", "s") == ()
    assert store.get("g", "op") is None
    assert store.replay("g", "op", {"id": "op"}) is None
    assert not store.path.parent.exists()
    store.path.parent.mkdir()
    with closing(sqlite3.connect(store.path)) as db:
        db.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
    previous = store.path.read_bytes()
    with pytest.raises(WorkbenchError, match="OPERATION_STORAGE"):
        _register(store)
    assert store.path.read_bytes() == previous
