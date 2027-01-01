"""Sparse, locally confirmed inverses and durable per-operation evidence."""

from contextlib import closing
from dataclasses import replace
from threading import get_ident
from types import SimpleNamespace

from PyQt6.QtWidgets import QApplication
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
from transbridge.application.workbench_api.history import confirm_undo, preview_undo, reconcile, request_undo
from transbridge.application.workbench_api.proposals import Proposal
from transbridge.application.workbench_edits import translation_edit
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.persistence.project_store import reads
from transbridge.persistence.v2.deferred_variant_rows import DeferredVariantRows
from transbridge.persistence.v2.ids import ProjectId, VariantId, VariantRef
from transbridge.persistence.v2.variant import SourceFingerprint, VariantAggregate, VariantEntryState, VariantSnapshot
from transbridge.persistence.workbench_operations import OperationStore
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.coordinators.workbench_dispatch import GuiDispatch
from transbridge.ui.workbench.external_control.commit import WorkbenchCommit
from transbridge.ui.workbench.external_control.operation_history import OperationHistory
from transbridge.ui.workbench.external_control.state_reader import StateReader

__all__ = ["current_project_factory"]

pytestmark = pytest.mark.integration


def _apply(store, command, snapshots, identity=("project", "variant", "fixture.esp")):
    record, _ = store.register(
        grant_id="grant",
        operation_id="apply",
        project_id=identity[0],
        variant_id=identity[1],
        source=identity[2],
        request={"method": "translation.propose"},
        proposals=tuple(Proposal(str(i), translation_edit(row, "建议 token")) for i, row in enumerate(snapshots)),
    )
    record = store.approve(record, record.proposals)
    command.apply(
        tuple(item.edit for item in record.approved), operation_id=record.project_operation_id, check=lambda: None
    )
    return store.update(record, "staged")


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
    preview = preview_undo(command, record)
    assert (len(preview.approved), len(preview.retained)) == (27, 1)
    unrelated = tuple(ctx.collection)[-1].identity
    assert ctx.update_projected_entry(unrelated, translation="无关词条").is_success
    store.revoke(record.grant_id)
    revision = ctx.variant_revision
    undone = confirm_undo(store, command, preview, check=lambda: None)
    assert ctx.variant_revision == revision + 1
    assert project.commands.result_is_staged(undone.project_operation_id)
    assert (undone.undo_of, undone.public()["count"]) == (record.project_operation_id, 27)
    assert undone.conflicts == preview.retained
    assert ctx.collection.get(first).translation == "用户修改"
    assert ctx.collection.get(unrelated).translation == "无关词条"
    assert all(ctx.collection.get(item.key).translation == "  旧译文  " for item in preview.approved)
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        confirm_undo(store, command, preview, check=lambda: None)
    assert ctx.variant_revision == revision + 1


def test_a_second_late_edit_rejects_all_27_and_preserves_every_revision(applied):
    project, store, command, record = applied
    ctx = project.context
    first, second = record.approved[:2]
    assert ctx.update_projected_entry(first.key, translation="第一次人工修改").is_success
    preview = preview_undo(command, record)
    assert len(preview.approved) == 27
    assert ctx.update_projected_entry(second.key, translation="第二次人工修改").is_success
    unchanged = project.aggregate.snapshot()
    with pytest.raises(WorkbenchError, match="ENTRY_CONFLICT"):
        confirm_undo(store, command, preview, check=lambda: None)
    assert project.aggregate.snapshot() == unchanged
    assert store.history("project", "variant", "fixture.esp")[0].status == "rejected"


def test_same_text_and_pending_requests_do_not_prove_a_commit(applied):
    project, store, command, record = applied
    with pytest.raises(WorkbenchError, match="SCOPE_DENIED"):
        request_undo(store, "another", "undo", record)
    pending = request_undo(store, record.grant_id, "undo", record)
    assert request_undo(store, record.grant_id, "undo", record) == pending
    assert pending.status == "awaiting_review"
    preview = preview_undo(command, record, pending)
    store.revoke(record.grant_id)
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        confirm_undo(store, command, preview, check=lambda: None)
    assert project.context.collection.snapshot(record.approved[0].key) == record.after[0]
    no_receipt = SimpleNamespace(result_receipt=lambda *_: None, result_is_staged=lambda _: False)
    unknown = reconcile(store, no_receipt, record)
    assert unknown.status == "unknown"
    with pytest.raises(WorkbenchError, match="UNDO_UNAVAILABLE"):
        preview_undo(command, unknown)
    missing = preview_undo(command, replace(record, after=()))
    assert len(missing.retained) == 28 and not missing.approved


def test_script_request_can_be_reviewed_again_after_a_late_conflict(applied):
    project, store, command, record = applied
    pending = request_undo(store, record.grant_id, "undo", record)
    review = preview_undo(command, record, pending)
    key = review.approved[0].key
    assert project.context.update_projected_entry(key, translation="用户修改").is_success
    with pytest.raises(WorkbenchError, match="ENTRY_CONFLICT"):
        confirm_undo(store, command, review, check=lambda: None)
    current = store.get(record.grant_id, "undo")
    assert current.status == "awaiting_review"
    refreshed = preview_undo(command, record, current)
    assert len(refreshed.approved) == 27 and len(refreshed.retained) == 1
    result = confirm_undo(store, command, refreshed, check=lambda: None)
    assert result.public()["count"] == 27
    assert project.context.collection.get(key).translation == "用户修改"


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
            preview = preview_undo(command, saved)
            assert len(preview.retained) == 1
            undo = confirm_undo(store, command, preview, check=lambda: None)
            assert undo.public()["count"] == 1
        assert set(seen) <= {keys[1]}
        assert ctx.collection.snapshot(keys[0]).translation == "保存前的人工修改"
        assert ctx.project_commands.save(_CONTEXT).is_success
        assert reconcile(store, ctx.project_commands, undo).status == "saved"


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


def test_history_dialog_reviews_on_demand_and_never_implicitly_approves(applied):
    project, store, _, record = applied
    app = QApplication.instance()
    ui = GuiDispatch()
    ui_thread = get_ident()
    state = _state(project)
    commit = WorkbenchCommit(project.context, state, on_ui=lambda callback: ui.call(callback, lambda: None))

    def read_receipt(*_):
        assert get_ident() != ui_thread

    commands = SimpleNamespace(result_receipt=read_receipt, result_is_staged=project.commands.result_is_staged)
    dialog = OperationHistory(
        None,
        store=store,
        commands=commands,
        commit=commit,
        identity=lambda: ("project", "variant", "fixture.esp"),
        binding=state.binding,
        save_failed=lambda: False,
        check_grant=lambda _: None,
    )
    pending = request_undo(store, record.grant_id, "undo", record)
    revision = project.context.variant_revision
    try:
        dialog.resize(720, 440)
        dialog.request_undo(pending, lambda: None)
        _wait_until(app, dialog.preview_button.isEnabled)
        assert not dialog.confirm.isEnabled()
        dialog.preview_button.click()
        _wait_until(app, dialog.confirm.isEnabled)
        assert "28" in dialog.confirm.text() and "token" in dialog.detail.toPlainText()
        assert project.context.variant_revision == revision
        dialog.confirm.click()
        _wait_until(app, lambda: dialog.refresh.isEnabled() and dialog.model.rows[0].status == "staged")
        assert project.context.variant_revision == revision + 1
        assert not dialog.confirm.isEnabled()
    finally:
        dialog.close()
