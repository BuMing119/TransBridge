"""Apply and undo edits directly through a real paged workbench and its operation journal."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from PyQt6.QtWidgets import QDialog
import pytest

from tests.integration.gui.test_project_paged_workbench import (
    _CONTEXT,
    _application,
    _begin_open,
    _create_batch_project,
    _wait_until,
    _workbench,
)
from transbridge.application.workbench_api.scopes import Grant
from transbridge.persistence.workbench_operations import OperationStore
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.workbench.external_control.commit import WorkbenchCommit
from transbridge.ui.workbench.external_control.edit_flow import EditFlow
from transbridge.ui.workbench.external_control.entry_reader import freeze_reader
from transbridge.ui.workbench.external_control.state_reader import StateReader

pytestmark = pytest.mark.integration


@pytest.fixture
def desk(tmp_path, monkeypatch):
    app = _application(monkeypatch)
    root = tmp_path / "data"
    database, _ = _create_batch_project(root, tmp_path)
    store = OperationStore(tmp_path / "operations.sqlite3")
    with _workbench(root, app) as (host, coordinator, _), ThreadPoolExecutor(max_workers=1) as script:
        failures = _begin_open(host, coordinator, database)
        _wait_until(app, lambda: host.project_open_worker is None)
        assert not failures
        ctx, window = host.context, host.workbench
        state = StateReader(ctx, window.preview)
        _wait_until(app, state.ready)
        keys = state.filtered()[-30:]
        grant = Grant(state.binding(), keys)
        case = SimpleNamespace(ctx=ctx, store=store, window=window, keys=keys, grant=grant, failed=False)
        flow = EditFlow(ctx, state, window, store=store, save_failed=lambda: case.failed)

        def call(fn, *args, **kwargs):
            future = script.submit(fn, grant.id, *args, check=grant.check, **kwargs)
            _wait_until(app, future.done)
            return future.result()

        def read():
            reader = freeze_reader(ctx)
            rows = script.submit(lambda: tuple(reader.read(keys))).result(timeout=5)
            snapshots = {row.snapshot.entry_key: row.snapshot for row in rows}
            return {f"r{i}": snapshots[key] for i, key in enumerate(keys)}

        before = read()
        changes = [{"ref": ref, "translation": f"  译文 token {ref}  "} for ref in before]

        def apply(evidence=before, *, op="edit", skip=0, **kwargs):
            params = {"scope_id": "scope1", "changes": changes[skip:]}
            return call(flow.apply, op, evidence, params, **kwargs)

        case.apply = apply
        case.read = read
        case.command = lambda method, op=None, target="edit": call(flow.command, op, method, {"id": target})
        case.flow = flow
        case.record = lambda: store.get(grant.id, "edit")
        try:
            yield case
        finally:
            flow.close()
            app.processEvents()


def test_stale_batch_is_atomic_then_fresh_subset_saves_and_undo_preserves_manual_edits(desk):
    ctx, keys = desk.ctx, desk.keys
    for key in keys[:2]:
        assert ctx.update_projected_entry(key, translation="用户修改").is_success
    revision = ctx.variant_revision
    with pytest.raises(WorkbenchError, match="ENTRY_CONFLICT"):
        desk.apply(op="stale")
    assert desk.command("history.status", target="stale")["status"] == "rejected"
    assert ctx.variant_revision == revision
    assert all(not ctx.collection.snapshot(key).translation for key in keys[2:])

    applied = desk.apply(desk.read(), skip=2)
    assert (applied["status"], applied["count"], applied["conflict_count"]) == ("staged", 28, 0)
    assert all(ctx.collection.snapshot(key).translation == "用户修改" for key in keys[:2])
    assert ctx.collection.snapshot(keys[-1]).translation == "译文 token r29"
    assert desk.command("history.status") == applied
    desk.failed = True
    assert desk.command("history.status")["status"] == "save_failed"
    assert ctx.project_commands.save(_CONTEXT).is_success
    desk.failed = False
    saved = desk.command("history.status")
    assert saved["status"] == "saved" and desk.apply({}, skip=2) == saved

    assert ctx.update_projected_entry(keys[2], translation="留存手改").is_success
    inverse = desk.command("history.undo", "inverse")
    assert (inverse["status"], inverse["count"], inverse["conflict_count"]) == ("staged", 27, 1)
    assert ctx.collection.snapshot(keys[2]).translation == "留存手改"
    assert all(not ctx.collection.snapshot(key).translation for key in keys[3:])
    revision = ctx.variant_revision
    assert desk.command("history.status", target="inverse") == inverse
    assert desk.command("history.undo", "inverse") == inverse
    assert ctx.variant_revision == revision
    assert not any(dialog.isVisible() for dialog in desk.window.findChildren(QDialog))


def test_retry_no_op_and_cancel_do_not_republish_an_applied_batch(desk):
    applied = desk.apply()
    assert applied["status"] == "staged" and applied["count"] == 30
    revision = desk.ctx.variant_revision
    assert desk.apply({}) == applied
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        desk.apply({}, skip=1)
    with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
        desk.command("history.cancel", "cancel")
    unchanged = desk.apply(desk.read(), op="same_text")
    assert unchanged["status"] == "unchanged" and unchanged["count"] == 0
    assert desk.ctx.variant_revision == revision


def test_undo_skips_a_batch_if_all_targets_have_changed(desk):
    assert desk.apply(skip=29)["count"] == 1
    key = desk.keys[-1]
    assert desk.ctx.update_projected_entry(key, translation="留存手改").is_success
    revision = desk.ctx.variant_revision
    inverse = desk.command("history.undo", "inverse")
    assert (inverse["status"], inverse["count"], inverse["conflict_count"]) == ("unchanged", 0, 1)
    assert desk.ctx.variant_revision == revision
    assert desk.ctx.collection.snapshot(key).translation == "留存手改"


def test_receipt_write_failure_retains_the_commit_without_replay_or_undo(desk, monkeypatch):
    original = desk.store.update

    def fail_receipt(record, status, **kwargs):
        if status == "staged":
            raise OSError("private failure")
        return original(record, status, **kwargs)

    monkeypatch.setattr(desk.store, "update", fail_receipt)
    with pytest.raises(WorkbenchError, match="RECEIPT_PENDING") as error:
        desk.apply()
    assert "private failure" not in str(error.value)
    assert desk.ctx.collection.snapshot(desk.keys[-1]).translation == "译文 token r29"
    revision = desk.ctx.variant_revision
    assert desk.apply({})["status"] == "staged"
    assert desk.ctx.variant_revision == revision and not desk.record().after
    with pytest.raises(WorkbenchError, match="UNDO_UNAVAILABLE"):
        desk.command("history.undo", "inverse")


def test_revoke_before_publication_prevents_writes(desk, monkeypatch):
    apply = WorkbenchCommit.apply

    def revoke_before_commit(*args, **kwargs):
        desk.grant.revoked.set()
        return apply(*args, **kwargs)

    monkeypatch.setattr(WorkbenchCommit, "apply", revoke_before_commit)
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        desk.apply()
    assert desk.record().status == "cancelled"
    assert not desk.ctx.dirty


def test_revoked_connection_cannot_undo_or_apply_again(desk):
    assert desk.apply()["status"] == "staged"
    revision = desk.ctx.variant_revision
    desk.grant.revoked.set()
    desk.flow.revoke(desk.grant.id)
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        desk.command("history.undo", "inverse")
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        desk.apply(op="second")
    assert desk.record().status == "staged"
    assert desk.ctx.variant_revision == revision


def test_request_expiring_while_waiting_for_storage_does_not_create_a_batch(desk, monkeypatch):
    expired = False
    register = desk.store.register

    def request_check():
        if expired:
            raise WorkbenchError("TIMEOUT")

    def expire_before_transaction(**kwargs):
        nonlocal expired
        expired = True
        return register(**kwargs)

    monkeypatch.setattr(desk.store, "register", expire_before_transaction)
    with pytest.raises(WorkbenchError, match="TIMEOUT"):
        desk.apply(request_check=request_check)
    assert desk.record() is None
    assert not desk.ctx.dirty


def test_timeout_after_publication_allows_lookup_without_reapplying(desk, monkeypatch):
    expired = False
    update = desk.store.update

    def request_check():
        if expired:
            raise WorkbenchError("TIMEOUT")

    def expire_after_receipt(record, status, **kwargs):
        nonlocal expired
        result = update(record, status, **kwargs)
        if status == "staged":
            expired = True
        return result

    monkeypatch.setattr(desk.store, "update", expire_after_receipt)
    with pytest.raises(WorkbenchError, match="TIMEOUT"):
        desk.apply(request_check=request_check)
    revision = desk.ctx.variant_revision
    assert desk.command("history.status")["status"] == "staged"
    assert desk.apply({})["status"] == "staged"
    assert desk.ctx.variant_revision == revision
