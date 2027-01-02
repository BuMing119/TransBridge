# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Apply saved desktop results through the authoritative three-way merge command."""

from __future__ import annotations

from transbridge.application.tasks.desktop_scope import is_workbench_origin
from transbridge.application.translation.result_merge import ResultConflictPolicy
from transbridge.application.translation.saved_candidates import apply_saved_candidates, saved_candidate_change
from transbridge.application.translation.task_merge_evidence import TaskMergeEvidenceStore
from transbridge.persistence.v2.ids import ProjectId, VariantId, VariantRef

from .task_runtime_bridge import TaskRuntimeBridge


def _check_workbench_target(ctx, record, candidates, policy, reviewed_revision):
    registration = ctx.captured_workbench_source
    if (
        not registration
        or (record.get("result_kind") != "download" and record.get("source_key") != registration["source_id"])
        or any(change.base.entry_key.namespace.value != registration["namespace"] for change in candidates)
    ):
        raise ValueError("请切回任务原来源后再合入保存的成果。")
    if policy == ResultConflictPolicy.PREFER_INCOMING and reviewed_revision is None:
        raise ValueError("覆盖人工修改前请先核对译文和阶段并明确确认。")


def merge_saved_results(
    ctx, store, record, payload, *, policy=None, execution=None, evidence=None, reviewed_revision=None
):
    """Reapply existing successful results without entering any model execution path."""
    from transbridge.application.tasks.result_application import ResultApplication

    from .translation_task_results import defer_merge_receipt, task_ports

    _app, commands, context, identity, _root = task_ports(ctx, record=record)
    policy = ResultConflictPolicy(policy or record.get("conflict_policy", "keep_current"))
    rows = (payload or {}).get("rows", ())
    if record.get("result_kind") not in {None, "download", "import", "dictionary"} or not rows:
        raise ValueError("此任务没有可合入的已保存译文。")
    candidates = tuple(saved_candidate_change(row) for row in rows)
    workbench = is_workbench_origin(record["origin"])
    if workbench:
        _check_workbench_target(ctx, record, candidates, policy, reviewed_revision)
    evidence = evidence or TaskMergeEvidenceStore(store.run_directory(record["task_id"]), record["task_id"])
    application_service = ResultApplication.for_commands(store, commands)

    commit_warnings = []

    def commit(mutation):
        cancellation = getattr(ctx, "cancellation_token", None)
        if cancellation is not None:
            cancellation.raise_if_cancelled()
        if execution is None:
            mutation()
            return
        executed = False

        def publish():
            nonlocal executed
            mutation()
            executed = True

        try:
            # A pause can arrive between worker admission and dispatch to the window.
            # Fail closed in that narrow interval so the user can resume or merge later.
            options = {"wait": False} if isinstance(execution, TaskRuntimeBridge) else {}
            decision = execution.commit(execution.ref.run_id, publish, **options)
        except Exception as exc:
            if not executed:
                raise
            commit_warnings.append(f"合入已完成，但执行回执尚未保存：{exc}")
            return
        if not decision.accepted and executed:
            commit_warnings.append(f"合入已完成，但执行回执未确认：{decision.reason}")
        elif not decision.accepted:
            raise RuntimeError(f"任务成果已保留，合入未获执行：{decision.reason}")

    def command(operation_id):
        if workbench:
            ctx.require_editable(frozenset(change.base.entry_key for change in candidates))
        operation = {"operation_id": operation_id} if operation_id is not None else {}
        if reviewed_revision is not None:
            operation["expected_variant_revision"] = reviewed_revision
        return commands.merge_entry_states(
            candidates,
            context,
            expected_variant_ref=VariantRef(VariantId(identity[1]), ProjectId(identity[0])),
            policy=policy,
            before_commit=lambda plan: evidence.save(candidates, plan, policy),
            commit_mutation=commit,
            **operation,
        )

    def merge(operation_id):
        return ctx.safe_mutate_wait(lambda: command(operation_id))

    outcome = apply_saved_candidates(
        recovery=store,
        service=application_service,
        task_id=record["task_id"],
        identity=identity,
        candidates=candidates,
        policy=policy,
        writer=evidence,
        merge=merge,
        rows=rows,
        decision="merge" if reviewed_revision is None else f"merge:{reviewed_revision}",
    )
    result = outcome.result
    if not result.is_success:
        details = "; ".join(item.message for item in result.diagnostics)
        raise RuntimeError(f"成果已保存，合入未完成：{details}")
    plan = result.value
    acknowledged = outcome.evidence_saved
    summary = {
        "applied_count": len(plan.applied),
        "unchanged_count": len(plan.unchanged_keys),
        "kept_current_count": len(plan.kept_current_keys),
        "pending_count": len(plan.pending),
        "receipt_saved": acknowledged,
        "policy": policy.value,
    }
    if outcome.application is not None:
        state = outcome.application.state.value
        summary.update(application_state=state, receipt_saved=state == "committed")
    if outcome.previously_applied:
        return summary, ""
    warning = "; ".join(filter(None, (evidence.error, *commit_warnings)))
    applied = {row.entry_key for row in plan.applied} | set(plan.unchanged_keys)
    kept = set(plan.kept_current_keys)
    pending = {row.entry_key: row.reason for row in plan.pending}
    rows = [
        {
            **row,
            "applied": _key(row) in applied,
            "decision": "accepted" if _key(row) in applied else "rejected" if _key(row) in kept else row["decision"],
            "merge_status": "applied" if _key(row) in applied else "kept_current" if _key(row) in kept else "pending",
            "merge_reason": pending.get(_key(row), ""),
            "decision_revision": row.get("decision_revision", 0) + 1,
        }
        for row in (payload or {}).get("rows", ())
    ]
    try:
        store.save_results(record["task_id"], rows)
        record.update(store.update_metadata(record["task_id"], merge=summary, merge_error=warning))
    except (OSError, ValueError) as exc:
        warning = f"合入已完成，但成果状态回执尚未保存：{exc}"
        acknowledged = False
    if not acknowledged:
        defer_merge_receipt(record["task_id"], evidence=evidence, summary=summary, rows=rows)
    return summary, warning


def _key(row):
    from transbridge.application.io.identity import EntryKey

    return EntryKey.from_dict(row["entry_key"])
