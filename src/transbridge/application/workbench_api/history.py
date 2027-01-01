# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reconcile external operation evidence and prepare a locally confirmed inverse."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from uuid import uuid4

from transbridge.application.projects.storage_contracts import SaveReceipt
from transbridge.application.workbench_edits import EntryEdit
from transbridge.sdk.protocol import WorkbenchError

from .operations import OperationRecord
from .proposals import Proposal, review_proposals


def _saved_evidence(record: OperationRecord, receipt: SaveReceipt):
    """Validate the operation, complete outcome set and exact saved entry revisions."""
    expected = {item.key: item.after for item in record.approved}
    if (
        receipt.operation_id != record.project_operation_id
        or receipt.project_id.value != record.project_id
        or receipt.variant_id.value != record.variant_id
        or not expected
        or len(receipt.application_outcomes) != len(expected)
    ):
        return "unknown", None
    states = {entry.entry_key: entry for entry in receipt.entries}
    if len(states) != len(receipt.entries):
        return "unknown", None
    confirmed = []
    for key, disposition, translation, stage in receipt.application_outcomes:
        after = expected.pop(key, None)
        if after is None or (after.translation, after.stage) != (translation, stage):
            return "unknown", None
        if disposition == "discarded-or-superseded":
            continue
        row = states.pop(key, None)
        if (
            disposition != "applied"
            or row is None
            or row.tombstone
            or (row.translation, row.stage.value) != (translation, stage)
            or row.revision < after.revision
        ):
            return "unknown", None
        # A later edit can restore the same string, but never the same revision.
        if row.revision == after.revision:
            confirmed.append(after)
    if states:
        return "unknown", None
    return ("saved" if len(confirmed) == len(record.approved) else "superseded"), tuple(confirmed)


def reconcile(store, commands, record: OperationRecord, *, save_failed: bool = False) -> OperationRecord:
    """Run on a worker. Never replay a command, even when its response was lost."""
    if record.status not in {"committing", "staged", "save_failed", "unknown"}:
        return record
    receipt = commands.result_receipt(record.project_id, record.project_operation_id)
    if receipt is not None:
        status, after = _saved_evidence(record, receipt)
    elif commands.result_is_staged(record.project_operation_id):
        status, after = ("save_failed" if save_failed else "staged"), None
    else:
        status, after = "unknown", None
    if record.status == status:
        return record
    if record.status == "committing":
        # The command owner may still need its revision to acknowledge the commit.
        # Do not synthesize missing undo evidence from the proposed contents.
        return replace(record, status=status, after=())
    try:
        return store.update(record, status, after=after)
    except WorkbenchError as error:
        if error.code == "OPERATION_CONFLICT":
            # A history refresh and a script status poll can observe the same receipt.
            current = store.get(record.grant_id, record.operation_id)
            if (
                current is not None
                and current.project_operation_id == record.project_operation_id
                and current.status in {status, "saved", "superseded"}
            ):
                return current
        raise


@dataclass(frozen=True, slots=True)
class UndoPreview:
    original: OperationRecord
    request: OperationRecord | None
    approved: tuple[Proposal, ...]
    retained: tuple[str, ...]


def _inverse(record: OperationRecord) -> tuple[Proposal, ...]:
    if record.undo_of or record.status not in {"staged", "save_failed", "saved", "superseded"}:
        raise WorkbenchError("UNDO_UNAVAILABLE", "该操作没有可核验的提交结果。")
    evidence = {row.entry_key: row for row in record.after}
    # Undo restores literal values, including leading spaces and placeholder-like text.
    return tuple(
        Proposal(item.ref, EntryEdit(item.after, item.before.translation, item.before.stage))
        for item in record.approved
        if evidence.get(item.key) == item.after
    )


def request_undo(store, grant_id: str, operation_id: str, record: OperationRecord, *, check=None) -> OperationRecord:
    """Only register an inverse for review. Approval has no remote endpoint."""
    if grant_id != record.grant_id:
        raise WorkbenchError("SCOPE_DENIED", "请在原工程的本机操作历史中核对。")
    return _register(store, grant_id, operation_id, record, check=check)


def _register(store, grant_id, operation_id, record, *, check):
    proposals = _inverse(record)
    if not proposals:
        raise WorkbenchError("UNDO_UNAVAILABLE", "没有足够证据自动撤销这次修改，请手动核对。")
    request, _ = store.register(
        grant_id=grant_id,
        operation_id=operation_id,
        project_id=record.project_id,
        variant_id=record.variant_id,
        source=record.source,
        request={"method": "history.request_undo", "id": record.operation_id},
        proposals=proposals,
        undo_of=record.project_operation_id,
        check=check,
    )
    return request


def preview_undo(commit, original: OperationRecord, request: OperationRecord | None = None) -> UndoPreview:
    """Compute one exact candidate set. Applying this set must never silently shrink it."""
    if request is not None and (
        request.status != "awaiting_review"
        or request.undo_of != original.project_operation_id
        or (request.project_id, request.variant_id, request.source, request.grant_id)
        != (original.project_id, original.variant_id, original.source, original.grant_id)
    ):
        raise WorkbenchError("SCOPE_DENIED", "撤销请求与原操作不一致。")
    inverse = _inverse(original)
    eligible = {item.key for item in inverse}
    retained = [
        f"{item.before.legacy_id}　保存前被替换或缺少提交依据" for item in original.approved if item.key not in eligible
    ]
    approved = []
    if inverse:
        actual = commit.inspect(tuple(item.key for item in inverse))
        for review in review_proposals(inverse, actual.current, editing=actual.editing, conflicts=actual.conflicts):
            if review.conflict:
                retained.append(f"{review.proposal.before.legacy_id}　{review.conflict}")
            else:
                approved.append(review.proposal)
    return UndoPreview(original, request, tuple(approved), tuple(retained))


def confirm_undo(store, commit, preview: UndoPreview, *, check: Callable[[], None]) -> OperationRecord:
    """Persist the local decision, then let the same authority revalidate all targets atomically."""
    if not preview.approved:
        raise WorkbenchError("UNDO_UNAVAILABLE", "没有可以撤销的词条。")
    check()
    request = preview.request or _register(store, uuid4().hex, uuid4().hex, preview.original, check=check)
    committing = store.approve(request, preview.approved, conflicts=preview.retained)
    try:
        result = commit.apply(
            tuple(item.edit for item in preview.approved), operation_id=committing.project_operation_id, check=check
        )
    except WorkbenchError as error:
        if error.code in {"ENTRY_CONFLICT", "ENTRY_EDITING", "WORKBENCH_NOT_EDITABLE", "READ_STALE"}:
            store.update(committing, "awaiting_review" if preview.request else "rejected")
        elif error.code in {"BINDING_EXPIRED", "SCOPE_DENIED"}:
            store.update(committing, "cancelled")
        else:
            store.update(committing, "unknown")
        raise
    except Exception as exc:
        store.update(committing, "unknown")
        raise WorkbenchError("COMMIT_UNKNOWN", "撤销结果待核对，请检查工作台与操作记录。") from exc
    try:
        staged = store.update(committing, "staged")
    except Exception as exc:
        raise WorkbenchError("RECEIPT_PENDING", "撤销已提交，回执未登记。请核对工程，不要重复撤销。") from exc
    if result.projection_failed:
        raise WorkbenchError("PROJECTION_FAILED", "撤销已提交，请重新加载工作台核对。")
    return staged
