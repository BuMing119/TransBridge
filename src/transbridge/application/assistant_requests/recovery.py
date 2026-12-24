# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Conservative restart reconciliation; unknown effects are never replayed."""

from dataclasses import replace

from .admission import record_effect_outcome
from .dispatch import reconcile_dispatches
from .models import EffectStatus, ItemStatus, UserRequest
from .step_execution import recover_steps


def _recover_dispatch(request, dispatch, live_job_ids):
    if dispatch.step_specs and not dispatch.job_id:
        return recover_steps(request, dispatch, live_job_ids)
    if dispatch.status != "running" or dispatch.job_id in live_job_ids:
        return dispatch
    if dispatch.delegation is None:
        return replace(dispatch, status="outcome_unknown")
    current = (
        dispatch.execution.request_revision == request.revision
        and dispatch.delegation.lease_epoch == request.lease_epoch
    )
    return replace(dispatch, status="interrupted" if current else "cancelled")


def recover_request(
    request: UserRequest,
    *,
    live_job_ids: frozenset[str] = frozenset(),
    proven_outcomes: dict[str, tuple[str, str]] | None = None,
) -> UserRequest:
    """Only adapter-verified receipts may settle effects; missing jobs are not proof."""
    updated = request
    for effect in request.effects:
        if effect.status not in (
            EffectStatus.PREPARED,
            EffectStatus.BOUND,
            EffectStatus.RUNNING,
            EffectStatus.OUTCOME_UNKNOWN,
        ):
            continue
        proof = (proven_outcomes or {}).get(effect.effect_id)
        if proof:
            updated = record_effect_outcome(
                updated,
                effect.effect_id,
                status=proof[0],
                receipt=proof[1],
                sequence=effect.last_sequence + 1,
                job_id=effect.job_id,
                run_id=effect.run_id,
            )
        elif not effect.job_id or effect.job_id not in live_job_ids:
            updated = record_effect_outcome(
                updated,
                effect.effect_id,
                status=EffectStatus.OUTCOME_UNKNOWN,
                receipt=effect.receipt,
                sequence=effect.last_sequence + 1,
                job_id=effect.job_id,
                run_id=effect.run_id,
            )
    # UI approval tokens are never persisted authority. The item still needs approval.
    items = tuple(
        replace(
            i,
            status=ItemStatus.WAITING,
            waiting_reasons=tuple("approval_revalidation" if r == "confirmation" else r for r in i.waiting_reasons),
        )
        if "confirmation" in i.waiting_reasons
        else i
        for i in updated.items
    )
    dispatches = tuple(_recover_dispatch(updated, d, live_job_ids) for d in updated.dispatches)
    lost_investigation = any(
        old.delegation is not None and old.status == "running" and new.status == "interrupted"
        for old, new in zip(updated.dispatches, dispatches)
    )
    if lost_investigation and not updated.terminal:
        # Only the existing explicit resume command may allow another paid turn.
        updated = replace(updated, pause_reasons=tuple(dict.fromkeys((*updated.pause_reasons, "user_interrupted"))))
    # A verified live job still owns its original grant and outstanding usage
    # reservations. Foreground admissions additionally require the live scheduler.
    live_grant = any(
        d.delegation is not None
        and d.status == "running"
        and d.job_id in live_job_ids
        and d.execution.request_revision == updated.revision
        and d.delegation.lease_epoch == updated.lease_epoch
        for d in dispatches
    )
    epoch = updated.lease_epoch if live_grant else updated.lease_epoch + 1
    return reconcile_dispatches(replace(updated, items=items, dispatches=dispatches, lease_epoch=epoch))


def request_recovery_preflight(service):
    """Preserve legacy recovery, reject association-blind retries of tracked effects."""
    from transbridge.application.contracts import RequestContext

    from .models import RequestError

    def check(run_id, owner, actor):
        if not getattr(owner, "session_id", None):
            return
        context = RequestContext(
            owner_id=owner.owner_id,
            session_id=owner.session_id,
            project_id=owner.project_id,
            variant_id=owner.variant_id,
            permissions=actor.permissions,
        )
        requests = service.requests(service.state(context))
        if any(record.run_id == run_id for request in requests for record in (*request.effects, *request.dispatches)):
            raise RequestError(
                "REQUEST_RECOVERY_REQUIRED", "该任务属于助手请求，请在原请求中核对结果并明确继续；不能直接重放旧任务。"
            )

    return check
