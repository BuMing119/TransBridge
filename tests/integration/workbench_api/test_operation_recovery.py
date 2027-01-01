"""Sparse script inverses and durable per-operation evidence."""

from contextlib import closing
from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.integration.gui.test_project_paged_workbench import (
    _CONTEXT,
    _application,
    _begin_open,
    _create_batch_project,
    _services,
    _wait_until,
    _workbench,
)
from tests.ui.fixtures.current_editing import current_project_factory
from transbridge.application.contracts import RequestContext
from transbridge.application.io.identity import EntryKey, EntryRevision, SourceNamespace
from transbridge.application.projects.assistant_undo import build_variant_inverse, capture_variant_undo
from transbridge.application.workbench_api.history import apply_changes, reconcile, undo
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.persistence.project_store import reads
from transbridge.persistence.v2.deferred_variant_rows import DeferredVariantRows
from transbridge.persistence.v2.ids import ProjectId, VariantId, VariantRef
from transbridge.persistence.v2.variant import SourceFingerprint, VariantAggregate, VariantEntryState, VariantSnapshot
from transbridge.persistence.workbench_operations import OperationStore
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.workbench.external_control.commit import WorkbenchCommit
from transbridge.ui.workbench.external_control.state_reader import StateReader

__all__ = ["current_project_factory"]

pytestmark = pytest.mark.integration


def _apply(store, command, snapshots, identity=("project", "variant", "fixture.esp")):
    before = {f"r{i}": row for i, row in enumerate(snapshots)}
    changes = [{"ref": ref, "translation": "建议 token"} for ref in before]
    return apply_changes(
        store,
        command,
        grant_id="grant",
        operation_id="apply",
        project_id=identity[0],
        variant_id=identity[1],
        source=identity[2],
        request={"method": "translation.apply", "scope_id": "scope1", "changes": changes},
        before=before,
        check=lambda: None,
    )


def _undo(store, command, record, *, operation_id="undo", grant_id="grant"):
    return undo(store, command, record, grant_id=grant_id, operation_id=operation_id, check=lambda: None)


def _state(project):
    return SimpleNamespace(
        binding=lambda: "window",
        editing=frozenset,
        editable=lambda: True,
        revision=lambda: (project.context.project_revision, project.context.variant_revision),
    )


@pytest.fixture
def applied(tmp_path, current_project_factory):
    store = OperationStore(tmp_path / "operations.sqlite3")
    rows = tuple(TranslationEntry(str(i), str(i), "同原文", "  旧译文  ", 1, "NPC_:FULL") for i in range(29))
    project = current_project_factory(rows)
    state = _state(project)
    command = WorkbenchCommit(project.context, state, on_ui=lambda callback: callback())
    record = _apply(store, command, tuple(row.snapshot() for row in rows[:28]))
    return project, store, command, record


def test_inverse_restores_27_exact_images_keeps_manual_changes_and_rejects_replay(applied):
    project, store, command, record = applied
    ctx = project.context
    first = record.approved[0].key
    assert ctx.update_projected_entry(first, translation="用户修改").is_success
    unrelated = tuple(ctx.collection)[-1].identity
    assert ctx.update_projected_entry(unrelated, translation="无关词条").is_success
    revision = ctx.variant_revision
    undone = _undo(store, command, record)
    assert ctx.variant_revision == revision + 1
    assert project.commands.result_is_staged(undone.project_operation_id)
    assert (undone.undo_of, undone.public()["count"]) == (record.project_operation_id, 27)
    assert undone.public()["conflict_count"] == 1
    assert ctx.collection.get(first).translation == "用户修改"
    assert ctx.collection.get(unrelated).translation == "无关词条"
    assert all(ctx.collection.get(item.key).translation == "  旧译文  " for item in undone.approved)
    assert _undo(store, command, record) == undone
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        _undo(store, command, record, operation_id="different")
    with pytest.raises(WorkbenchError, match="UNDO_UNAVAILABLE"):
        _undo(store, command, undone, operation_id="nested")
    assert ctx.variant_revision == revision + 1


def test_a_second_late_edit_rejects_all_27_and_retry_must_use_a_new_id(applied, monkeypatch):
    project, store, command, record = applied
    ctx = project.context
    first, second = record.approved[:2]
    assert ctx.update_projected_entry(first.key, translation="第一次人工修改").is_success
    inspect = command.inspect
    unchanged = None

    def race(keys):
        nonlocal unchanged
        inspected = inspect(keys)
        assert ctx.update_projected_entry(second.key, translation="第二次人工修改").is_success
        unchanged = project.aggregate.snapshot()
        return inspected

    with monkeypatch.context() as patch:
        patch.setattr(command, "inspect", race)
        with pytest.raises(WorkbenchError, match="ENTRY_CONFLICT"):
            _undo(store, command, record)
    assert project.aggregate.snapshot() == unchanged
    rejected = store.get(record.grant_id, "undo")
    assert rejected.status == "rejected" and len(rejected.approved) == 27
    assert _undo(store, command, record) == rejected
    assert project.aggregate.snapshot() == unchanged
    result = _undo(store, command, record, operation_id="retry")
    assert (result.public()["count"], result.public()["conflict_count"]) == (26, 2)
    assert ctx.collection.get(first.key).translation == "第一次人工修改"
    assert ctx.collection.get(second.key).translation == "第二次人工修改"


def test_same_text_does_not_prove_a_commit_or_allow_undo_from_another_grant(applied):
    project, store, command, record = applied
    with pytest.raises(WorkbenchError, match="SCOPE_DENIED"):
        _undo(store, command, record, grant_id="another")
    with pytest.raises(WorkbenchError, match="UNDO_UNAVAILABLE"):
        _undo(store, command, replace(record, after=()))
    assert project.context.collection.snapshot(record.approved[0].key) == record.after[0]
    no_receipt = SimpleNamespace(result_receipt=lambda *_: None, result_is_staged=lambda _: False)
    unknown = reconcile(store, no_receipt, record)
    assert unknown.status == "unknown"
    with pytest.raises(WorkbenchError, match="UNDO_UNAVAILABLE"):
        _undo(store, command, unknown)
    assert store.get(record.grant_id, "undo") is None


def test_revoking_after_apply_blocks_even_an_unchanged_inverse(applied):
    project, store, command, record = applied
    store.revoke(record.grant_id)
    revision = project.context.variant_revision
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        _undo(store, command, record)
    assert project.context.variant_revision == revision
    assert store.get(record.grant_id, "undo") is None


def test_project_receipt_recovery_checks_every_identity_and_outcome(tmp_path, monkeypatch):
    app = _application(monkeypatch)
    root = tmp_path / "data"
    database, _ = _create_batch_project(root, tmp_path)
    store = OperationStore(tmp_path / "operations.sqlite3")
    with _workbench(root, app) as (host, coordinator, _services_in_use):
        failures = _begin_open(host, coordinator, database)
        _wait_until(app, lambda: host.project_open_worker is None)
        assert not failures
        ctx = host.context
        state = StateReader(ctx, host.workbench.preview)
        _wait_until(app, state.ready)
        identity = (*ctx.active_version_identity, ctx.active_key)
        command = WorkbenchCommit(ctx, state, on_ui=lambda callback: callback())
        keys = state.filtered()[-2:]
        record = _apply(store, command, tuple(command.inspect(keys).current.values()), identity)
        failed = reconcile(store, ctx.project_commands, record, save_failed=True)
        assert failed.status == "save_failed"
        assert ctx.update_projected_entry(keys[0], translation="保存前的人工修改").is_success
        assert ctx.project_commands.save(_CONTEXT).is_success

    with closing(_services(root)) as restarted:
        commands = restarted.gui_project_commands
        reopened = OperationStore(store.path)
        recovery = reopened.get("grant", "apply")
        genuine = commands.result_receipt(identity[0], recovery.project_operation_id)
        with monkeypatch.context() as patch:
            patch.setattr(commands, "result_receipt", lambda *_: replace(genuine, operation_id="different"))
            recovery = reconcile(reopened, commands, recovery)
            assert recovery.status == "unknown"
        saved = reconcile(reopened, commands, recovery)
        assert saved.status == "superseded"
        assert reconcile(reopened, commands, recovery) == saved
        assert [row.entry_key for row in saved.after] == [keys[1]]
    with _workbench(root, app) as (host, coordinator, _services_in_use):
        failures = _begin_open(host, coordinator, database)
        _wait_until(app, lambda: host.project_open_worker is None)
        assert not failures
        ctx = host.context
        state = StateReader(ctx, host.workbench.preview)
        _wait_until(app, state.ready)
        command = WorkbenchCommit(ctx, state, on_ui=lambda callback: callback())
        seen = []
        decode = reads.decode_entry

        def watch(row):
            entry = decode(row)
            seen.append(entry.state.entry_key)
            return entry

        with monkeypatch.context() as patch:
            patch.setattr(reads, "decode_entry", watch)
            undone = _undo(store, command, saved)
            assert (undone.public()["count"], undone.public()["conflict_count"]) == (1, 1)
        assert set(seen) <= {keys[1]}
        assert ctx.collection.snapshot(keys[0]).translation == "保存前的人工修改"
        assert ctx.project_commands.save(_CONTEXT).is_success
        assert reconcile(store, ctx.project_commands, undone).status == "saved"


def test_sparse_assistant_receipt_and_inverse_never_open_full_deferred_range():
    namespace = SourceNamespace("source")
    key = EntryKey(namespace, "100000")
    ref = VariantRef(VariantId("variant"), ProjectId("project"))
    old = VariantEntryState(key, "旧译文", 1)
    changed = replace(old, translation="新译文", revision=EntryRevision(1))
    reads = []

    def single(keys):
        reads.extend(keys)
        return (old,)

    def forbidden(*args):
        pytest.fail("A one-row inverse attempted a full Variant scan")

    rows = DeferredVariantRows(forbidden, single, forbidden)
    before = VariantSnapshot(ref, (SourceFingerprint(namespace, "a" * 64),), rows)
    after = replace(before, revision=1, entries=rows.patched((changed,)))
    receipt = capture_variant_undo(before, after, keys=(key,))
    inverse = build_variant_inverse(after, receipt, run_id="undo")
    aggregate = VariantAggregate(after)
    aggregate.commit(inverse, RequestContext("test", run_id="undo"))
    assert aggregate.snapshot().entries.get(key) == replace(old, revision=EntryRevision(2))
    assert reads == [key]
