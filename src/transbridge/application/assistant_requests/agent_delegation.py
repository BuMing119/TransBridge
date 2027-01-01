# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Stage a parent outside chat history, then publish an entire reserved batch or a refusal."""

from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

from transbridge.application.assistant_agents.budget import LimitReached
from transbridge.application.assistant_agents.capabilities import AGENT_STARTS, RESUME_AGENT
from transbridge.application.assistant_agents.options import AgentOptionError
from transbridge.application.assistant_agents.proposal import parse_tasks
from transbridge.application.assistant_feedback import Failure, classify_failure, failure_text
from transbridge.persistence.v2.ids import SessionId, SessionRef

from .admission import validate_turn
from .agent_intent import needs_check_reference
from .agent_messages import request_instructions
from .agent_resume import continuation_for, recheck_target, validate_source
from .control_results import control_receipt, control_request, record_control_receipt
from .models import AssistantExecutionRef, Delegation, ExecutionDispatch, RequestError
from .scheduler import ready_item_ids


def _validate_parent(parent, admission):
    calls = parent.get("tool_calls", ())
    if (
        parent.get("role") != "assistant"
        or not parent.get("message_id")
        or parent.get("control_turn_id") != admission.turn_id
        or len(calls) != 1
        or calls[0].get("name") not in AGENT_STARTS
        or not calls[0].get("id")
        or not isinstance(calls[0].get("arguments"), dict)
    ):
        raise RequestError("REQUEST_PROTOCOL_INVALID", "invalid delegation parent")
    return calls[0]


def _prior(service, context, state, staged):
    snapshot = service.lifecycle.read_session(SessionRef(SessionId(context.session_id)), context)
    parent = staged["parent"]
    call = parent["tool_calls"][0]
    history = snapshot.backend_messages()
    parents = [
        m
        for m in history
        if m.get("message_id") == parent["message_id"] or any(c["id"] == call["id"] for c in m.get("tool_calls", ()))
    ]
    receipts = [m for m in history if m.get("tool_call_id") == call["id"]]
    if not parents and not receipts:
        return None
    if (
        len(parents) != 1
        or len(receipts) != 1
        or receipts[0].get("name") != call["name"]
        or any(parents[0].get(key) != parent.get(key) for key in ("message_id", "tool_calls", "control_turn_id"))
        or state.get("message_owners", {}).get(parent["message_id"]) != staged["request_id"]
        or parents[0].get("delegation_revision") != staged["revision"]
    ):
        raise RequestError("COMMAND_PAYLOAD_CONFLICT", "delegation call conflicts with committed history")
    return deepcopy(receipts[0])


def stage_delegation(service, context, admission, parent):
    call = _validate_parent(parent, admission)
    staged = {"request_id": admission.request_id, "revision": admission.request_revision, "parent": deepcopy(parent)}
    with service.serialized(context), service.scheduler.serialized():
        state = service.state(context)
        control_request(service, context, admission, state)
        prior = _prior(service, context, state, staged)
        if prior is not None:
            return prior

        def apply(state):
            request = control_request(service, context, admission, state)
            validate_turn(request, admission, tool_name=call["name"], scheduler=service.scheduler)
            if state.setdefault("pending_delegation", staged) != staged:
                raise RequestError("COMMAND_PAYLOAD_CONFLICT", "another delegation is pending")

        service.transact(context, apply)
    return None


def _publish(service, context, staged, receipt, *, admission=None, dispatches=()):
    parent = dict(staged["parent"], delegation_revision=staged["revision"])
    owner = staged["request_id"]

    def apply(state):
        if state.get("pending_delegation") != staged:
            raise RequestError("REQUEST_STATE_CHANGED", "delegation staging has changed")
        if dispatches:
            request = control_request(service, context, admission, state)
            ready = ready_item_ids(request)
            for dispatch in dispatches:
                ids = dispatch.execution.item_ids
                validate_turn(request, admission, tool_name=receipt["name"], scheduler=service.scheduler, item_ids=ids)
                if dispatch.delegation.resume_source:
                    validate_source(request, dispatch.delegation.resume_source)
                if not set(ids).issubset(ready):
                    raise RequestError("REQUEST_STATE_CHANGED", "delegation target is no longer ready")
            updated = replace(request, dispatches=(*request.dispatches, *dispatches))
            state["requests"] = [updated.to_dict() if row["request_id"] == owner else row for row in state["requests"]]
        state.pop("pending_delegation")
        state.setdefault("message_owners", {})[parent["message_id"]] = owner
        state.setdefault("recorded_ids", []).append(parent["message_id"])
        record_control_receipt(state, receipt, owner)

    service.transact(context, apply, append_messages=(parent, receipt))
    return receipt


def _reject(service, context, staged, reason, *, failure=Failure.CANCELLED):
    call = staged["parent"]["tool_calls"][0]
    receipt = control_receipt(call["id"], call["name"], {"error": reason}, True, failure=failure)
    return _publish(service, context, staged, receipt)


def recover_delegation(service, context):
    with service.serialized(context):
        state = service.state(context)
        staged = state.get("pending_delegation")
        if staged is None:
            return None
        if _prior(service, context, state, staged) is not None:
            service.transact(context, lambda state: state.pop("pending_delegation", None))
            return None
        return _reject(service, context, staged, "委派受理前中断，未启动调查。")


def _dispatch(request, admission, batch, reservation, continuation):
    run = reservation.run
    execution = AssistantExecutionRef(
        request.request_id,
        request.revision,
        run.task.item_ids,
        uuid4().hex,
        run.dispatch_id,
        admission.turn_id,
        request.session_id,
        request.work_round_id,
    )
    delegation = Delegation(
        batch,
        request.lease_epoch,
        reservation.scope_ref,
        run.task.goal,
        tuple(sorted(run.capabilities)),
        run.task.skills,
        output=run.task.output,
        service_id=run.task.service_id,
        model_display_name=run.model_display_name,
        config_revision=run.config_revision,
        resumed_from=continuation.run_id if continuation else "",
        resume_source=continuation.source if continuation else "",
    )
    return ExecutionDispatch(run.dispatch_id, execution, reservation.job_id, run.run_id, delegation=delegation)


def admit_delegation(service, context, admission, parent, runtime, *, cancelled=None):
    """Reservations cannot start until the Session has committed every dispatch."""
    with service.serialized(context), service.scheduler.serialized():
        prior = stage_delegation(service, context, admission, parent)
        if prior is not None:
            return prior
        state = service.state(context)
        staged = state["pending_delegation"]
        request = control_request(service, context, admission, state)
        call = _validate_parent(staged["parent"], admission)
        batch = uuid4().hex
        reservations = []
        committed = False
        option_failure = Failure.CHANGED
        try:
            continuation = None
            if runtime is None:
                raise AgentOptionError("调查功能未开启。")
            if request.agent_edit_sources:
                raise AgentOptionError("修改建议时不能自动重新检查。")
            if call["name"] == RESUME_AGENT:
                continuation = continuation_for(service, context, request, call["arguments"])
                tasks = (continuation.task,)
            else:
                instructions = request_instructions(request, state)
                if not instructions or recheck_target(request, state) or needs_check_reference(instructions):
                    raise AgentOptionError("追加检查须核对上次结果。")
                tasks = parse_tasks(
                    call["arguments"],
                    models=getattr(runtime, "models_enabled", False),
                )
                if any(
                    d.delegation
                    and d.execution.request_revision == request.revision
                    and set(d.execution.item_ids).intersection(task.item_ids)
                    for d in request.dispatches
                    for task in tasks
                ):
                    raise AgentOptionError("这些事项已检查过，请先查看结果。")
            ready = set(ready_item_ids(request)).intersection(admission.ready_item_ids)
            if not all(ready.issuperset(t.item_ids) for t in tasks):
                raise ValueError("委派不可用或目标不在就绪项中")
            option_failure = Failure.MODEL
            if continuation:
                runtime.validate_batch(request, tasks, continuation=continuation)
            else:
                runtime.validate_batch(request, tasks)
            for task in tasks:
                if cancelled and cancelled():
                    raise ValueError("委派已取消")
                reservations.append(runtime.reserve(request, task, uuid4().hex))
            dispatches = tuple(_dispatch(request, admission, batch, r, continuation) for r in reservations)
            if cancelled and cancelled():
                raise ValueError("委派已取消")
            receipt = control_receipt(
                call["id"],
                call["name"],
                {
                    "accepted": True,
                    "batch_id": batch,
                    "run_ids": [d.run_id for d in dispatches],
                    **({"resumed_from": continuation.run_id} if continuation else {}),
                },
                False,
            )
            _publish(service, context, staged, receipt, admission=admission, dispatches=dispatches)
            committed = True
        except AgentOptionError as exc:
            return _reject(service, context, staged, str(exc), failure=option_failure)
        except LimitReached as exc:
            reason = classify_failure(exc)
            return _reject(service, context, staged, failure_text(reason), failure=reason)
        except (ValueError, PermissionError, RuntimeError) as exc:
            if isinstance(exc, RequestError) and exc.code == "ADMISSION_PERSIST_FAILED":
                raise
            reason = Failure.CANCELLED if cancelled and cancelled() else classify_failure(exc)
            return _reject(service, context, staged, failure_text(reason, fallback="未能开始检查。"), failure=reason)
        finally:
            if not committed:
                for reservation in reversed(reservations):
                    reservation.discard()
    for reservation in reservations:
        reservation.start()
    return receipt
