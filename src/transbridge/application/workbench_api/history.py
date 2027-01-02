# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Apply or undo one script command and reconcile its durable receipt."""

from collections.abc import Callable
from dataclasses import replace

from transbridge.application.projects.storage_contracts import SaveReceipt
from transbridge.application.workbench_edits import EntryEdit
from transbridge.sdk.protocol import WorkbenchError

from .operations import OperationRecord
from .proposals import Proposal, build_proposals, review_proposals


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
            # Two status polls can observe the same receipt.
            current = store.get(record.grant_id, record.operation_id)
            if (
                current is not None
                and current.project_operation_id == record.project_operation_id
                and current.status in {status, "saved", "superseded"}
            ):
                return current
        raise


def apply_changes(
    store, commit, *, grant_id, operation_id, project_id, variant_id, source, request, before, check
) -> OperationRecord:
    """Reserve the exact edits read by this script before touching the working copy."""
    check()
    proposals = build_proposals(before, request["changes"])
    record, created = store.register(
        grant_id=grant_id,
        operation_id=operation_id,
        project_id=project_id,
        variant_id=variant_id,
        source=source,
        request=request,
        proposals=proposals,
        check=check,
    )
    return _commit(store, commit, record, check) if created and proposals else record


def _inverse(commit, record: OperationRecord) -> tuple[tuple[Proposal, ...], tuple[str, ...]]:
    if record.undo_of or record.status not in {"staged", "save_failed", "saved", "superseded"}:
        raise WorkbenchError("UNDO_UNAVAILABLE", "该操作没有可核验的提交结果。")
    if not record.after and record.status != "superseded":
        raise WorkbenchError("UNDO_UNAVAILABLE", "该操作缺少提交回执，无法撤销。")
    evidence = {row.entry_key: row for row in record.after}
    candidates = []
    conflicts = []
    for item in record.approved:
        if evidence.get(item.key) != item.after:
            conflicts.append(f"{item.before.legacy_id}　保存前被替换或缺少提交依据")
            continue
        # Restore literal values, including leading spaces and placeholder-like text.
        candidates.append(Proposal(item.ref, EntryEdit(item.after, item.before.translation, item.before.stage)))
    if not candidates:
        return (), tuple(conflicts)
    actual = commit.inspect(tuple(item.key for item in candidates))
    edits = []
    for row in review_proposals(candidates, actual.current, editing=actual.editing, conflicts=actual.conflicts):
        if row.conflict:
            conflicts.append(f"{row.proposal.before.legacy_id}　{row.conflict}")
        else:
            edits.append(row.proposal)
    return tuple(edits), tuple(conflicts)


def undo(store, commit, record: OperationRecord, *, grant_id, operation_id, check) -> OperationRecord:
    """Skip later manual edits, then commit the remaining inverse as one exact batch."""
    if grant_id != record.grant_id:
        raise WorkbenchError("SCOPE_DENIED", "只能撤销本次连接下提交的修改。")
    check()
    proposals, conflicts = _inverse(commit, record)
    inverse, created = store.register(
        grant_id=grant_id,
        operation_id=operation_id,
        project_id=record.project_id,
        variant_id=record.variant_id,
        source=record.source,
        request={"method": "history.undo", "id": record.operation_id},
        proposals=proposals,
        undo_of=record.project_operation_id,
        conflicts=conflicts,
        check=check,
    )
    return _commit(store, commit, inverse, check) if created and proposals else inverse


def _commit(store, commit, record: OperationRecord, check: Callable[[], None]) -> OperationRecord:
    """Only the worker which reserved this ID may publish the edit."""
    try:
        result = commit.apply(
            tuple(item.edit for item in record.approved), operation_id=record.project_operation_id, check=check
        )
    except WorkbenchError as error:
        if error.code in {"ENTRY_CONFLICT", "ENTRY_EDITING", "WORKBENCH_NOT_EDITABLE", "READ_STALE"}:
            store.update(record, "rejected")
        elif error.code in {"BINDING_EXPIRED", "TARGET_CHANGED", "SOURCE_CHANGED", "SCOPE_DENIED", "TIMEOUT"}:
            # The publication guard refused the commit. Once published, commit_edits
            # returns a CommitResult even if the notification or receipt fails.
            store.update(record, "cancelled")
        else:
            store.update(record, "unknown")
        raise
    except Exception as exc:
        store.update(record, "unknown")
        raise WorkbenchError("COMMIT_UNKNOWN", "提交结果未知。") from exc
    try:
        staged = store.update(record, "staged")
    except Exception as exc:
        raise WorkbenchError("RECEIPT_PENDING", "修改已提交，回执未登记。") from exc
    if result.projection_failed:
        raise WorkbenchError("PROJECTION_FAILED", "修改已提交，工作台视图未刷新。")
    return staged
