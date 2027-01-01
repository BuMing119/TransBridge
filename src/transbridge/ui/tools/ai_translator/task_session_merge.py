# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Small frozen result payloads and publication, independent of session capture."""

from __future__ import annotations

from transbridge.application.tasks.result_application import ResultApplication
from transbridge.application.translation.result_merge import ResultEntryChange, ResultEntryState, ResultMergePlan
from transbridge.application.translation.saved_candidates import commit_saved_candidates

from .task_merge_record import finish_merge_record
from .version_operations import require_success


def freeze_changes(draft, keys):
    draft.require_keys(keys)
    return tuple(
        ResultEntryChange(entry_state(draft.originals[key]), entry_state(draft.collections[key].get(key)))
        for key in keys
    )


def entry_state(entry):
    return ResultEntryState(entry.identity, entry.original, entry.translation, entry.stage, entry.context or "")


def freeze_application(session, candidates):
    """Freeze the authoritative command port before background execution."""
    persistence = session._persistence
    writer, policy = session.merge_evidence_writer, session.policy
    task_store = getattr(session, "task_store", None)
    recovery = task_store.recovery() if task_store is not None else None
    task_id = session.task_result_run_id
    service = ResultApplication.for_commands(recovery, session._ctx.project_commands) if recovery is not None else None

    def preserve(plan):
        if writer is None:
            if plan.conflicts:
                raise RuntimeError("合入冲突证据尚未保存，当前内容保持原样。")
        else:
            writer.save(candidates, plan, policy)

    merge = persistence.freeze_merge_translation(
        candidates, policy, commit_mutation=session.commit_mutation, before_commit=preserve
    )

    def operation():
        outcome = commit_saved_candidates(
            recovery=recovery,
            service=service,
            task_id=task_id,
            identity=session.version_identity,
            candidates=candidates,
            policy=policy,
            merge=merge,
        )
        if outcome.result is None:
            return None, None
        result = require_success(outcome.result)
        if not isinstance(result.value, ResultMergePlan):
            # Never write an acknowledgement for a missing command receipt.
            return result, None
        pending = finish_merge_record(
            result.value,
            candidates,
            policy,
            writer=None if outcome.previously_applied else writer,
            service=service,
            application=outcome.application,
        )
        return result, pending

    return operation


def accept_result(session, plan, candidates):
    if not isinstance(plan, ResultMergePlan):
        session.merge_unconfirmed = True
        raise RuntimeError("无法核实合并结果，请先核对工程中的译文。")
    applied = {row.entry_key for row in plan.applied} | set(plan.unchanged_keys)
    session._applied_keys.update(applied)
    values = {row.incoming.entry_key: row.incoming for row in candidates}
    values.update({row.entry_key: row for row in plan.applied})
    for key in applied:
        row = values[key]
        session._applied_values[key] = (row.original, row.translation, row.stage, row.context or "")
    session._commit_result = plan
    session.project_write_confirmed = False
    if plan.applied:
        signal = (
            getattr(session._ctx, "collection_changed", None)
            if session._ctx.active_version_identity == session.version_identity
            else None
        )
        if signal is not None:
            signal.emit(getattr(session._ctx, "collection", None))
    return plan


def apply_result(session, candidates):
    """Commit selected fields against the current version; retain the frozen task base."""
    if getattr(session, "task_store", None) is not None:
        result, session.pending_merge_record = freeze_application(session, candidates)()
        if result is not None:
            session._persistence.acknowledge_merge(result)
        return accept_result(session, result.value if result is not None else None, candidates)
    persistence = session._persistence

    def preserve(plan):
        # Never overwrite later edits unless the exact current/base/incoming
        # evidence is durable first. A disk failure leaves live data untouched.
        if session.merge_evidence_writer is None:
            if plan.conflicts:
                raise RuntimeError("合入冲突证据尚未保存，当前内容保持原样。")
            return
        session.merge_evidence_writer.save(candidates, plan, session.policy)

    result = require_success(
        persistence.merge_translation(
            candidates, session.policy, commit_mutation=session.commit_mutation, before_commit=preserve
        )
    )
    plan = result.value
    if isinstance(plan, ResultMergePlan):
        session.pending_merge_record = finish_merge_record(
            plan, candidates, session.policy, writer=session.merge_evidence_writer, service=None, application=None
        )
    return accept_result(session, plan, candidates)
