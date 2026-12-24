# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Persist request intent when a user controls jobs from another application entrypoint."""

from dataclasses import replace

from transbridge.application.contracts import RequestContext
from transbridge.application.tasks import JobState, TaskAccessError

from .journal import EventCause
from .models import RequestError
from .reducer import require_open

AGENT_JOB_TYPE = "assistant.agent"
AGENT_JOB_METADATA = "assistant_delegation"


def is_agent_job(specification) -> bool:
    """The immutable job kind or marker alone suffices to deny ordinary model access."""
    metadata = dict(specification.metadata)
    return (
        specification.job_type == AGENT_JOB_TYPE
        or AGENT_JOB_METADATA in metadata
        or metadata.get("job_type") == AGENT_JOB_TYPE
    )


def agent_dispatch(service, state, snapshot):
    """Resolve the unique saved investigation owning a native task snapshot."""
    owner, ref = snapshot.owner, snapshot.ref
    metadata = dict(snapshot.specification.metadata)
    matches = [
        (request, dispatch)
        for request in service.requests(state)
        for dispatch in request.dispatches
        if dispatch.job_id == ref.job_id or dispatch.run_id == ref.run_id
    ]
    if len(matches) != 1:
        raise RequestError("REQUEST_SCOPE_MISMATCH", "调查任务缺少唯一的委派归属")
    request, dispatch = matches[0]
    execution = dispatch.execution
    scope = dict(request.scope)
    if (
        snapshot.specification.job_type != AGENT_JOB_TYPE
        or metadata.get(AGENT_JOB_METADATA) != "true"
        or metadata.get("assistant_request_id") != request.request_id
        or metadata.get("assistant_request_revision") != str(execution.request_revision)
        or metadata.get("assistant_dispatch_id") != dispatch.dispatch_id
        or dispatch.delegation is None
        or dispatch.job_id != ref.job_id
        or dispatch.run_id != ref.run_id
        or execution.dispatch_id != dispatch.dispatch_id
        or execution.request_id != request.request_id
        or execution.session_id != owner.session_id
        or request.session_id != owner.session_id
        or any(scope.get(k) != getattr(owner, k) for k in ("owner_id", "session_id", "project_id", "variant_id"))
    ):
        raise RequestError("REQUEST_SCOPE_MISMATCH", "调查任务的请求、修订、分派或运行归属不一致")
    return request, dispatch


def _control_agent(service, context, snapshot, action, apply, *, parent):
    state = service.state(context)
    request, dispatch = agent_dispatch(service, state, snapshot)
    controls = state.get("agent_controls", {}).get(dispatch.run_id, {})
    if action != "cancel":
        require_open(request, dispatch.execution.request_revision)
        if (
            state.get("session_tombstone")
            or dispatch.status != "running"
            or dispatch.delegation.lease_epoch != request.lease_epoch
            or controls.get("cancelled")
        ):
            raise RequestError("TURN_LEASE_STALE", "调查已经结束或许可已失效")
        if action == "resume":
            if parent and controls.get("paused"):
                return snapshot
            if request.pause_reasons or any(
                item.waiting_reasons for item in request.items if item.item_id in dispatch.execution.item_ids
            ):
                raise RequestError("REQUEST_PAUSED", "所属请求或事项仍有等待原因")
    if parent:
        # The request command already owns the parent reason. Do not copy it
        # into the run's independent pause state.
        if snapshot.is_terminal or snapshot.state in {JobState.QUEUED, JobState.CANCELLING}:
            return snapshot
        return apply()

    def persist(current):
        agent_dispatch(service, current, snapshot)
        current.setdefault("agent_controls", {})[dispatch.run_id] = {
            "paused": action == "pause",
            "cancelled": action == "cancel",
        }

    result = apply()
    service.transact(
        context,
        persist,
        cause=EventCause(
            f"agent.{action}",
            "user",
            {"request_ids": [request.request_id], "job_ids": [dispatch.job_id], "run_ids": [dispatch.run_id]},
            record_unchanged=True,
        ),
    )
    return result


def request_task_control(service, runtime, *, parent=False):
    def control(ref, actor, action, *, expected_revision=None):
        snapshot = runtime.get(ref, actor)
        owner = snapshot.owner
        operation = {"cancel": runtime.cancel, "pause": runtime.pause, "resume": runtime.resume}[action]
        delegated = is_agent_job(snapshot.specification)
        if not delegated and (
            not owner.session_id or not dict(snapshot.specification.metadata).get("assistant_request_id")
        ):
            return operation(ref, actor, expected_revision=expected_revision)
        context = RequestContext(
            owner.owner_id,
            session_id=owner.session_id,
            project_id=owner.project_id,
            variant_id=owner.variant_id,
            permissions=actor.permissions,
        )
        if delegated:
            try:
                with service.serialized(context):
                    result = _control_agent(
                        service,
                        context,
                        snapshot,
                        action,
                        lambda: operation(ref, actor, expected_revision=expected_revision),
                        parent=parent,
                    )
                if not parent:
                    service.notify(owner.session_id)
                return result
            except RequestError as error:
                raise TaskAccessError(error.code, str(error)) from error
        # Emergency cancellation remains possible even if persistence is unavailable.
        cancelled = operation(ref, actor, expected_revision=expected_revision) if action == "cancel" else None
        try:
            with service.serialized(context):
                requests = service.requests(service.state(context))
                request = next(
                    (r for r in requests if any(record.run_id == ref.run_id for record in (*r.effects, *r.dispatches))),
                    None,
                )
                if request is None:
                    raise RequestError("REQUEST_RECOVERY_REQUIRED", "任务的原请求关联缺失，不能恢复执行")
                record = next(
                    record for record in (*request.effects, *request.dispatches) if record.run_id == ref.run_id
                )
                ids = set(record.execution.item_ids)
                if action == "resume":
                    require_open(request, record.execution.request_revision)
                    if request.pause_reasons or any(
                        i.waiting_reasons and set(i.waiting_reasons) != {"user_job_control"}
                        for i in request.items
                        if i.item_id in ids
                    ):
                        raise RequestError("REQUEST_PAUSED", "原请求仍暂停或有独立等待原因，不能直接恢复任务")
                    if getattr(record, "status", "") == "outcome_unknown":
                        raise RequestError("OUTCOME_UNKNOWN", "请先核对旧操作结果")
                result = (
                    cancelled if cancelled is not None else operation(ref, actor, expected_revision=expected_revision)
                )

                def record_control(current):
                    items = tuple(
                        replace(
                            item,
                            waiting_reasons=tuple(r for r in item.waiting_reasons if r != "user_job_control")
                            if action == "resume"
                            else tuple(dict.fromkeys((*item.waiting_reasons, "user_job_control"))),
                        )
                        if item.item_id in ids
                        else item
                        for item in current.items
                    )
                    return replace(current, items=items)

                service.update_request(
                    context,
                    request.request_id,
                    record_control,
                    cause=EventCause(
                        f"task.{action}",
                        "user",
                        {
                            "job_ids": [ref.job_id],
                            "run_ids": [ref.run_id],
                        },
                    ),
                )
            service.notify(owner.session_id)
            return result
        except RequestError as error:
            detail = f"取消信号已发送，但请求记录失败：{error}" if action == "cancel" else str(error)
            raise TaskAccessError(error.code, detail) from error

    return control
