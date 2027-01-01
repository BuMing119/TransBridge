"""Use the real review, journal, paged project, command facade, save and undo UI."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from PyQt6.QtWidgets import QMessageBox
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
from transbridge.ui.workbench.external_control.edit_flow import EditFlow
from transbridge.ui.workbench.external_control.edit_review import EditReview
from transbridge.ui.workbench.external_control.entry_reader import freeze_reader
from transbridge.ui.workbench.external_control.navigation import Navigation
from transbridge.ui.workbench.external_control.operation_history import OperationHistory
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
        grant = Grant(state.binding(), "selection", keys, propose=True)
        case = SimpleNamespace(app=app, ctx=ctx, store=store, window=window, keys=keys, grant=grant, failed=False)
        navigation = Navigation(ctx, window.preview, state)
        flow = EditFlow(ctx, state, navigation, window, store=store, save_failed=lambda: case.failed)

        def call(fn, *args, **kwargs):
            future = script.submit(fn, grant.id, *args, check=grant.check, **kwargs)
            _wait_until(app, future.done)
            return future.result()

        reader = freeze_reader(ctx)
        rows = script.submit(lambda: tuple(reader.read(keys))).result(timeout=5)
        snapshots = {row.snapshot.entry_key: row.snapshot for row in rows}
        before = {f"r{i}": snapshots[key] for i, key in enumerate(keys)}
        params = {
            "scope_id": "scope1",
            "changes": [{"ref": ref, "translation": f"  译文 token {ref}  "} for ref in before],
        }
        case.propose = lambda evidence=before, op="proposal", **kwargs: call(
            flow.propose, op, evidence, params, **kwargs
        )
        case.command = lambda method, op=None, target="proposal": call(flow.command, op, method, {"id": target})
        case.flow = flow
        case.record = lambda: store.get(grant.id, "proposal")
        try:
            yield case
        finally:
            flow.close()
            app.processEvents()


def _show_review(desk):
    desk.flow.review()
    _wait_until(desk.app, lambda: desk.window.findChild(EditReview) is not None)
    return desk.window.findChild(EditReview)


def test_review_subset_save_and_request_locally_confirmed_undo(desk):
    ctx, keys = desk.ctx, desk.keys
    revision = ctx.variant_revision
    offered = desk.propose()
    assert offered["status"] == "awaiting_review"
    assert desk.flow.pending_count == 1
    assert desk.propose({}) == offered and desk.flow.pending_count == 1
    assert ctx.variant_revision == revision and desk.window.findChild(EditReview) is None
    for key in keys[:2]:
        assert ctx.update_projected_entry(key, translation="用户修改").is_success
    dialog = _show_review(desk)
    assert len(dialog.model.checked()) == 28
    assert not ctx.collection.snapshot(keys[-1]).translation
    dialog.apply_button.click()
    _wait_until(desk.app, lambda: desk.flow.pending_count == 0)
    assert ctx.collection.snapshot(keys[0]).translation == "用户修改"
    assert ctx.collection.snapshot(keys[-1]).translation == "译文 token r29"
    status = desk.command("history.status")
    assert (status["status"], status["count"], status["conflict_count"]) == ("staged", 28, 2)
    desk.failed = True
    assert desk.command("history.status")["status"] == "save_failed"
    assert ctx.project_commands.save(_CONTEXT).is_success
    desk.failed = False
    saved = desk.command("history.status")
    assert saved["status"] == "saved" and desk.propose({}) == saved
    for box in desk.window.findChildren(QMessageBox):
        box.close()
    assert ctx.update_projected_entry(keys[2], translation="留存手改").is_success
    assert desk.command("history.request_undo", "inverse")["status"] == "awaiting_review"
    history = desk.window.findChild(OperationHistory)
    _wait_until(desk.app, lambda: history.preview_button.isEnabled() and history.model.rows)
    history.preview_button.click()
    _wait_until(desk.app, history.confirm.isEnabled)
    assert "27 条" in history.confirm.text()
    assert ctx.collection.snapshot(keys[-1]).translation == "译文 token r29"
    history.confirm.click()
    _wait_until(desk.app, lambda: history.refresh.isEnabled() and history.model.rows[0].status == "staged")
    inverse = desk.command("history.status", target="inverse")
    assert (inverse["status"], inverse["count"], inverse["conflict_count"]) == ("staged", 27, 1)
    assert ctx.collection.snapshot(keys[2]).translation == "留存手改"
    assert all(not ctx.collection.snapshot(key).translation for key in keys[3:])


def test_drift_at_confirmation_reopens_whole_batch_then_revoke_cancels_review(desk):
    assert desk.propose()["status"] == "awaiting_review"
    dialog = _show_review(desk)
    assert len(dialog.model.checked()) == 30
    assert desk.ctx.update_projected_entry(desk.keys[-1], translation="迟到修改").is_success
    dialog.apply_button.click()
    _wait_until(desk.app, lambda: dialog.isEnabled() and len(dialog.model.checked()) == 29)
    assert desk.record().status == "awaiting_review"
    assert all(not desk.ctx.collection.snapshot(key).translation for key in desk.keys[:-1])
    assert desk.ctx.collection.snapshot(desk.keys[-1]).translation == "迟到修改"
    desk.grant.revoked.set()
    desk.flow.revoke(desk.grant.id)
    _wait_until(desk.app, lambda: desk.record().status == "cancelled")
    assert not desk.flow.pending_count
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        desk.propose({})


def test_remote_approval_is_unavailable_and_the_user_can_reject(desk):
    assert desk.propose()["status"] == "awaiting_review"
    with pytest.raises(WorkbenchError, match="UNKNOWN_METHOD"):
        desk.command("history.approve", "approve")
    dialog = _show_review(desk)
    dialog.reject_button.click()
    _wait_until(desk.app, lambda: desk.flow.pending_count == 0)
    assert desk.command("history.status")["status"] == "rejected"
    assert not desk.ctx.dirty


def test_receipt_write_failure_retains_the_commit_without_replay_or_undo(desk, monkeypatch):
    desk.propose()
    dialog = _show_review(desk)
    original = desk.store.update

    def fail_receipt(record, status, **kwargs):
        if status == "staged":
            raise OSError("private failure")
        return original(record, status, **kwargs)

    monkeypatch.setattr(desk.store, "update", fail_receipt)
    dialog.apply_button.click()
    _wait_until(desk.app, lambda: desk.flow.pending_count == 0)
    assert desk.ctx.collection.snapshot(desk.keys[-1]).translation == "译文 token r29"
    revision = desk.ctx.variant_revision
    notices = [box.text() for box in desk.window.findChildren(QMessageBox)]
    assert any("回执失败" in text for text in notices)
    assert all("private failure" not in text for text in notices)
    assert desk.propose({})["status"] == "staged"
    assert desk.ctx.variant_revision == revision and not desk.record().after
    with pytest.raises(WorkbenchError, match="UNDO_UNAVAILABLE"):
        desk.command("history.request_undo", "inverse")


def test_after_revoke_only_a_local_user_can_undo_an_applied_operation(desk):
    desk.propose()
    _show_review(desk).apply_button.click()
    _wait_until(desk.app, lambda: desk.flow.pending_count == 0)
    desk.grant.revoked.set()
    desk.flow.revoke(desk.grant.id)
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        desk.command("history.request_undo", "inverse")
    assert desk.record().status == "staged"
    desk.flow.history()
    history = desk.window.findChild(OperationHistory)
    _wait_until(desk.app, lambda: history.preview_button.isEnabled() and history.model.rows)
    history.preview_button.click()
    _wait_until(desk.app, history.confirm.isEnabled)
    history.confirm.click()
    _wait_until(desk.app, lambda: history.refresh.isEnabled() and len(history.model.rows) == 2)
    assert all(not desk.ctx.collection.snapshot(key).translation for key in desk.keys)


def test_request_expiring_while_waiting_for_storage_does_not_create_pending_batch(desk, monkeypatch):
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
        desk.propose(request_check=request_check)
    assert desk.record() is None
    assert not desk.flow.pending_count and not desk.ctx.dirty


def test_cancel_only_targeted_batch_and_close_revokes_the_remaining_one(desk):
    desk.propose()
    desk.propose(op="second")
    assert desk.flow.pending_count == 2
    _show_review(desk)
    assert desk.command("history.cancel", "cancel")["status"] == "cancelled"
    assert desk.flow.pending_count == 1
    assert desk.command("history.status", target="second")["status"] == "awaiting_review"
    desk.flow.close()
    assert desk.flow.pending_count == 0
    _wait_until(desk.app, lambda: desk.store.get(desk.grant.id, "second").status == "cancelled")
    assert not desk.ctx.dirty
