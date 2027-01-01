# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Preserve only consumed files, actual check results, choices and local publication evidence."""

from contextlib import contextmanager

from .scope import TransferLog, active, event, observe, rows, step, wire_record


class DownloadLog(TransferLog):
    def __init__(self, project_id, operation_id, request):
        super().__init__(
            "download",
            project_id,
            operation_id=operation_id,
            local_project_id=request.project_id,
            variant_id=request.variant_id,
        )
        self.files_read = set()
        self.check_ids = {}

    def preview(self, preview):
        self.status = (
            "partial" if preview.retryable else "pending" if preview.deferred or preview.updates else "completed"
        )
        event(
            "preview",
            updates=preview.updates,
            unchanged=preview.unchanged,
            deferred=preview.deferred,
            retryable=preview.retryable,
        )

    def applied(self, receipt):
        self.status = "partial" if receipt.retryable or receipt.requires_review else "completed"
        event(
            "download_result",
            updated=receipt.updated,
            requires_review=receipt.requires_review,
            retryable=receipt.retryable,
        )


def _entry(entry):
    return {
        "entry_key": entry.entry_key.to_dict(),
        "original": entry.original,
        "translation": entry.translation,
        "context": entry.context,
        "stage": entry.stage,
        "deleted": entry.deleted,
    }


def _snapshot(entry):
    return {
        **_entry(entry),
        "remote_id": entry.external_ref.opaque_id if entry.external_ref is not None else None,
        "context_order": entry.context_order,
        "revision": entry.remote_revision if hasattr(entry, "remote_revision") else entry.revision.value,
    }


@observe
def downloaded(source_id, path, file_id, records, entries):
    log = active()
    if isinstance(log, DownloadLog):
        log.files_read.add(source_id)
    with step(source_id=source_id, path=path, file_id=file_id):
        event("download_file", count=len(entries))
        rows(
            "download_rows",
            (
                {
                    **wire_record(record),
                    "entry_key": entry.entry_key.to_dict(),
                    "remote_revision": entry.remote_revision,
                    "context_order": entry.context_order,
                    **({"normalized_context": entry.context} if entry.context != record.get("context", "") else {}),
                }
                for record, entry in zip(records, entries, strict=True)
            ),
        )


@contextmanager
def _check_scope(project_id, check_id):
    if active() is not None:
        yield
        return
    log = TransferLog("sync_check", project_id, operation_id=check_id)
    try:
        with log.bind():
            yield
    finally:
        log.close()


def sync_check(plan, project_id, check_id, source, stale_decisions):
    with _check_scope(project_id, check_id), step(check_id=check_id, plan_id=plan.plan_id):
        _check(plan, check_id, source, stale_decisions)


@observe
def _check(plan, check_id, source, stale_decisions):
    reviews = plan.upload_review or plan.download_review
    event(
        "sync_check",
        operation=plan.operation.value,
        policy=plan.conflict_policy.value,
        source_id=source.source_id if source is not None else None,
        stale_decisions=stale_decisions,
    )
    if source is not None:
        log = active()
        if isinstance(log, DownloadLog):
            log.check_ids[plan.plan_id] = check_id
        rows("local_entries", map(_snapshot, source.local_entries))
        if isinstance(log, DownloadLog) and source.source_id in log.files_read:
            rows("remote_revisions", (entry.remote_revision for entry in source.remote_entries))
        else:
            rows("remote_entries", map(_snapshot, source.remote_entries))
    else:
        # A standalone plan may only expose the rows that required review.
        rows("local_entries", (_snapshot(row.local) for row in reviews))
        if len(reviews) != len(plan.items):
            event("detail_unavailable", projection="non_reviewed_snapshots")
    rows(
        "decisions",
        (
            {
                "entry_key": item.entry_key.to_dict(),
                "action": item.action.value,
                "reason": item.reason,
                "policy": item.conflict_policy.value,
                "remote_id": item.external_ref.opaque_id if item.external_ref is not None else None,
            }
            for item in plan.items
        ),
    )
    rows(
        "review",
        (
            {
                "entry_key": row.local.entry_key.to_dict(),
                "row_id": row.row_id,
                "reason": row.reason,
                "selected_choice": row.selected_choice,
                "resolved": row.resolved,
                "allow_remote_choice": row.allow_remote_choice,
                "local_occurrences": row.local_occurrences,
                "candidates": [
                    {
                        "choice": candidate.token,
                        "selectable": candidate.selectable,
                        "reason": candidate.reason,
                        "entries": [
                            _snapshot(entry) if source is None else entry.remote_revision
                            for entry in candidate.equivalent_entries or (candidate.entry,)
                        ],
                    }
                    for candidate in row.candidates
                ],
            }
            for row in reviews
        ),
    )


@observe
def merge_candidates(plan, candidates, policy, overrides):
    checks = active().check_ids
    event(
        "merge_inputs",
        checks=[
            {"source_id": source.source_id, "plan_id": item.plan_id, "check_id": checks.get(item.plan_id)}
            for source, item in zip(plan.sources, plan.plans, strict=True)
        ],
        policy=policy.value,
    )
    rows(
        "merge_candidates",
        (
            {"incoming": _entry(change.incoming), "policy": overrides.get(change.base.entry_key, policy).value}
            for change in candidates
        ),
    )


@observe
def merge_outcome(result, *, reconciled=False):
    event(
        "merge_result",
        success=result.is_success,
        reconciled=reconciled,
        diagnostics=[item.code for item in result.diagnostics],
    )
    if not result.is_success:
        return
    plan = result.value
    rows("applied", map(_entry, plan.applied))
    rows("unchanged", (key.to_dict() for key in plan.unchanged_keys))
    rows("kept_current", (key.to_dict() for key in plan.kept_current_keys))
    rows(
        "merge_conflicts",
        (
            {
                "entry_key": conflict.entry_key.to_dict(),
                "current": _entry(conflict.current) if conflict.current is not None else None,
                "decision": conflict.decision,
                "reason": conflict.reason,
            }
            for conflict in plan.conflicts
        ),
    )
