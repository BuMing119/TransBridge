# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""The original window owns pending reviews, including after the client exits."""

from functools import partial

from transbridge.application.workbench_api.operations import OperationRecord
from transbridge.application.workbench_api.proposals import Proposal, review_proposals
from transbridge.sdk.protocol import WorkbenchError

from .edit_review import EditReview


class ReviewQueue:
    """Keep only pending IDs in memory. Load and compare their evidence on a worker."""

    def __init__(self, parent, *, store, commit, check_grant, submit, notify, changed, locate):
        self._parent = parent
        self._store = store
        self._commit = commit
        self._check_grant = check_grant
        self._submit = submit
        self._notify = notify
        self._changed = changed
        self._locate = locate
        self._pending: dict[tuple[str, str], None] = {}
        self._active: tuple[str, str] | None = None
        self._record: OperationRecord | None = None
        self._dialog: EditReview | None = None

    @property
    def count(self):
        return len(self._pending)

    def enqueue(self, record):
        key = (record.grant_id, record.operation_id)
        if key not in self._pending:
            self._pending[key] = None
            self._changed(self.count)

    def remove(self, key):
        if key == self._active:
            dialog = self._dialog
            self._dialog = self._record = self._active = None
            if dialog is not None:
                dialog.finish_review()
        if key in self._pending:
            del self._pending[key]
            self._changed(self.count)

    def revoke(self, grant_id):
        revoked = [key for key in self._pending if key[0] == grant_id]
        for key in revoked:
            del self._pending[key]
        if self._active and self._active[0] == grant_id:
            self.remove(self._active)
        if revoked:
            self._changed(self.count)

    def open(self):
        if self._dialog is not None:
            self._dialog.raise_()
            self._dialog.activateWindow()
        elif not self._pending:
            self._notify("当前没有待审核的译文建议。")
        elif self._active is None:
            self._active = next(iter(self._pending))
            self._refresh()

    def _refresh(self):
        key = self._active
        self._submit(partial(self._inspect, key), partial(self._present, key))

    def _inspect(self, key):
        self._check_grant(key[0])
        record = self._store.get(*key)
        if record is None or record.status != "awaiting_review" or record.undo_of:
            return None
        state = self._commit(key[0]).inspect(tuple(p.key for p in record.proposals))
        items = review_proposals(record.proposals, state.current, editing=state.editing, conflicts=state.conflicts)
        conflicts = tuple(f"{item.proposal.ref} · {item.conflict}" for item in items if item.conflict)
        if conflicts != record.conflicts:
            record = self._store.update(record, "awaiting_review", conflicts=conflicts)
        return record, items

    def _present(self, key, result, error):
        if self._active != key:
            return
        if error:
            if self._dialog is None:
                self._active = None
                self._notify(error)
            else:
                self._dialog.show_error(error)
            return
        if result is None:
            self.remove(key)
            return
        self._record, items = result
        if self._dialog is not None:
            self._dialog.update_items(items)
            return
        self._dialog = EditReview(
            items,
            approve=self._approve,
            reject=partial(self._dismiss, "rejected"),
            cancel=partial(self._dismiss, "cancelled"),
            locate=self._locate,
            refresh=self._refresh,
            parent=self._parent,
        )
        self._dialog.show()

    def _dismiss(self, status):
        record = self._record
        self._dialog = None  # The dialog owns its local close event.
        self._active = self._record = None
        key = (record.grant_id, record.operation_id)

        def finish(_result, error):
            if error:
                self._notify(error)
            else:
                self.remove(key)

        self._submit(lambda: self._store.update(record, status), finish)

    def _approve(self, chosen: tuple[Proposal, ...]):
        self._submit(partial(self._apply, self._record, chosen), partial(self._applied, self._active))

    def _apply(self, record, chosen):
        check = partial(self._check_grant, record.grant_id)
        check()
        pending = self._store.approve(record, chosen)
        try:
            result = self._commit(record.grant_id).apply(
                tuple(item.edit for item in pending.approved), operation_id=pending.project_operation_id, check=check
            )
        except WorkbenchError as exc:
            if exc.code in {"ENTRY_CONFLICT", "ENTRY_EDITING", "WORKBENCH_NOT_EDITABLE", "READ_STALE"}:
                self._store.update(pending, "awaiting_review")
                return "refresh", exc.message or "目标发生变化，请重新核对。"
            self._store.update(pending, "cancelled" if exc.code == "BINDING_EXPIRED" else "unknown")
            return "finished", "本次修改未获确认，请在操作历史中核对结果。"
        except Exception as exc:
            self._store.update(pending, "unknown")
            raise WorkbenchError("COMMIT_UNKNOWN", "提交结果待核对，请检查操作历史，勿重复提交。") from exc
        try:
            self._store.update(pending, "staged")
        except Exception as exc:
            raise WorkbenchError("RECEIPT_FAILED", "已应用到工作台，记录回执失败。请核对工程后再撤销。") from exc
        if result.projection_failed:
            return "finished", "修改已提交，工作台显示未刷新。请核对工程并重新加载。"
        return "finished", f"已应用 {result.count} 条修改。可在操作历史中核对保存情况或撤销。"

    def _applied(self, key, result, error):
        if key != self._active:
            return
        if error:
            # Re-read the journal instead of enabling a second submission on an ambiguous outcome.
            self._notify(error)
            self._refresh()
            return
        status, message = result
        if status == "refresh":
            self._refresh()
        else:
            self.remove(key)
        self._notify(message)
