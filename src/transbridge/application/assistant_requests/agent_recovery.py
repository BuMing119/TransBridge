# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Stage the native terminal event and material together, then settle without model work."""

from dataclasses import asdict, replace
import json

from transbridge.application.assistant_agents.models import AgentResult
from transbridge.application.tasks import JobState
from transbridge.persistence.v2.models import PersistenceV2Error

from .agent_access import require_agent_access
from .agent_messages import close_agent_messages
from .journal import EventCause
from .models import RequestError, RequestStatus
from .reducer import converge
from .task_controls import agent_dispatch
from .transcript import AttachmentRef


def _binding(dispatch):
    grant = dispatch.delegation
    return {
        "session_id": dispatch.execution.session_id,
        "attempt_id": dispatch.execution.attempt_id,
        "turn_id": dispatch.execution.turn_id,
        "work_round_id": dispatch.execution.work_round_id,
        "job_id": dispatch.job_id,
        "lease_epoch": grant.lease_epoch,
        "scope_ref": grant.scope_ref,
        "batch_id": grant.batch_id,
        "item_ids": list(dispatch.execution.item_ids),
        "tools": list(grant.tools),
        "skills": list(grant.skills),
        "service_id": grant.service_id,
        "model_display_name": grant.model_display_name,
        "config_revision": grant.config_revision,
        "goal": grant.goal,
        "output": grant.output,
        "resumed_from": grant.resumed_from,
        "resume_source": grant.resume_source,
    }


def _current(request, dispatch, state):
    return (
        request.status == RequestStatus.OPEN
        and request.revision == dispatch.execution.request_revision
        and request.lease_epoch == dispatch.delegation.lease_epoch
        and not state.get("session_tombstone")
        and not state.get("agent_controls", {}).get(dispatch.run_id, {}).get("cancelled")
    )


def _settle(state, request, dispatch, sequence, *, data=None, ref=None):
    grant = dispatch.delegation
    status = "cancelled"
    if data is not None:
        grant = replace(grant, result_ref=ref.path)
        status = data["status"]
        state.setdefault("agent_results", {})[dispatch.run_id] = {
            "coverage": data["coverage"],
            "count": len(data["findings"]),
            "gaps": [gap[:200] for gap in data["gaps"][:3]],
            "failure": data.get("failure", ""),
        }
    terminal = replace(dispatch, status=status, last_sequence=sequence, delegation=grant)
    updated = converge(replace(request, dispatches=tuple(terminal if d == dispatch else d for d in request.dispatches)))
    state["requests"] = [
        updated.to_dict() if row["request_id"] == request.request_id else row for row in state["requests"]
    ]


def _terminal_data(request, dispatch, snapshot, result):
    if snapshot.state == JobState.COMPLETED:
        if not result or result.status not in {"completed", "partial"} or not result.findings or not result.coverage:
            raise RequestError("ARTIFACT_UNAVAILABLE", "调查缺少已核验结果")
    else:
        result = AgentResult(
            snapshot.state.value,
            gaps=result.gaps if result else ("调查中断",),
            coverage=result.coverage if result else None,
            failure=result.failure if result else "",
        )
    return {
        "kind": "assistant_agent_result",
        "version": 1,
        "request_id": request.request_id,
        "revision": dispatch.execution.request_revision,
        "dispatch_id": dispatch.dispatch_id,
        "run_id": dispatch.run_id,
        "scope": dict(request.scope),
        "binding": _binding(dispatch),
        "sequence": snapshot.sequence,
        "job_state": snapshot.state.value,
        **asdict(result),
    }


def stage_agent_result(service, context, run, snapshot, result):
    """Make a receipt recoverable before any findings or coverage become visible."""
    if (
        not snapshot.is_terminal
        or type(snapshot.sequence) is not int
        or snapshot.sequence < 0
        or snapshot.ref.owner_id != context.owner_id
        or any(
            getattr(snapshot.owner, key) != getattr(context, key)
            for key in ("owner_id", "session_id", "project_id", "variant_id")
        )
    ):
        raise RequestError("REQUEST_SCOPE_MISMATCH", "调查终态归属不符")
    refs = []
    cancelled = False

    def apply(state):
        nonlocal cancelled
        cancelled = False
        refs.clear()
        request, dispatch = agent_dispatch(service, state, snapshot)
        if (
            request.request_id != run.request_id
            or dispatch.run_id != run.run_id
            or dispatch.dispatch_id != run.dispatch_id
            or dispatch.execution.request_revision != run.revision
            or dispatch.execution.item_ids != run.task.item_ids
            or dispatch.delegation.goal != run.task.goal
            or dispatch.delegation.skills != run.task.skills
            or dispatch.delegation.service_id != run.task.service_id
            or dispatch.delegation.model_display_name != run.model_display_name
            or dispatch.delegation.config_revision != run.config_revision
            or dispatch.delegation.output != run.task.output
            or frozenset(dispatch.delegation.tools) != run.capabilities
        ):
            raise RequestError("REQUEST_SCOPE_MISMATCH", "调查分派不匹配")
        if dispatch.status != "running" or snapshot.sequence <= dispatch.last_sequence:
            return
        if run.run_id in state.get("pending_agent_results", {}):
            # A retry cannot replace the first durable native outcome with a later callback.
            return
        close_agent_messages(state, dispatch, snapshot.state.value)
        if not _current(request, dispatch, state):
            _settle(state, request, dispatch, snapshot.sequence)
            cancelled = True
            return
        data = _terminal_data(request, dispatch, snapshot, result)
        raw = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        try:
            ref = service.transcript_store.write_artifact(context.session_id, raw)
            saved = service.transcript_store.read_artifact(context.session_id, ref)
        except (OSError, PersistenceV2Error) as exc:
            raise RequestError("ARTIFACT_UNAVAILABLE", "调查材料写入或核对失败") from exc
        if saved != raw:
            raise RequestError("ARTIFACT_UNAVAILABLE", "调查材料与写入内容不符")
        refs.append(ref)
        state.setdefault("pending_agent_results", {})[run.run_id] = ref.to_dict()

    saved = service.transact(context, apply, artifact_refs=refs, cause=EventCause("agent.terminal"))
    if cancelled:
        service.notify(context.session_id)
    return run.run_id in saved.get("pending_agent_results", {})


def read_material(store, session_id, ref, dispatch):
    try:
        data = json.loads(store.read_artifact(session_id, ref))
    except (ValueError, OSError, PersistenceV2Error) as exc:
        raise RequestError("ARTIFACT_UNAVAILABLE", "调查材料缺失或损坏") from exc
    if (
        not isinstance(data, dict)
        or data.get("kind") != "assistant_agent_result"
        or type(data.get("version")) is not int
        or data["version"] != 1
        or data.get("request_id") != dispatch.execution.request_id
        or data.get("revision") != dispatch.execution.request_revision
        or data.get("run_id") != dispatch.run_id
        or data.get("dispatch_id") != dispatch.dispatch_id
        or ("binding" in data and data["binding"] != _binding(dispatch))
        or ("sequence" in data and dispatch.status != "running" and data["sequence"] != dispatch.last_sequence)
        or not isinstance(data.get("findings"), list)
    ):
        raise RequestError("REQUEST_SCOPE_MISMATCH", "调查材料与原分派不一致")
    return data


def _consume(service, context, state, run_id, pending):
    matches = [(r, d) for r in service.requests(state) for d in r.dispatches if d.run_id == run_id]
    if len(matches) != 1 or not matches[0][1].delegation:
        raise RequestError("REQUEST_SCOPE_MISMATCH", "暂存调查缺少唯一归属")
    request, dispatch = matches[0]
    ref = AttachmentRef.from_dict(pending)
    data = read_material(service.transcript_store, context.session_id, ref, dispatch)
    status = data.get("status")
    sequence = data.get("sequence")
    succeeded = data.get("job_state") == JobState.COMPLETED
    if (
        "binding" not in data
        or data.get("scope") != dict(request.scope)
        or request.session_id != context.session_id
        or request.request_id != dispatch.execution.request_id
        or dispatch.execution.session_id != request.session_id
        or type(sequence) is not int
        or sequence < 0
        or not isinstance(data.get("gaps"), list)
        or (succeeded and (status not in {"completed", "partial"} or not data["findings"] or not data.get("coverage")))
        or (not succeeded and (status not in {"failed", "cancelled"} or data.get("job_state") != status))
    ):
        raise RequestError("REQUEST_SCOPE_MISMATCH", "暂存调查终态无法与原任务核对")
    if dispatch.status != "running" or sequence <= dispatch.last_sequence:
        return False
    if _current(request, dispatch, state):
        try:
            require_agent_access(service, context, request.request_id, run_id, state=state)
        except RequestError as exc:
            if exc.code != "REQUEST_SCOPE_MISMATCH":
                raise
            # Keep the original result for audit, but never start a new paid turn
            # if access is absent on restart. Every future read rechecks the grant.
            request = replace(request, pause_reasons=tuple(dict.fromkeys((*request.pause_reasons, "user_interrupted"))))
        _settle(state, request, dispatch, sequence, data=data, ref=ref)
    else:
        _settle(state, request, dispatch, sequence)
    return True


def recover_agent_results(service, context, state, *, run_id=None):
    """Consume only durable outcomes inside the caller's Session transaction."""
    pending = state.get("pending_agent_results", {})
    changed = False
    for identity in tuple(pending):
        if run_id is None or identity == run_id:
            changed |= _consume(service, context, state, identity, pending.pop(identity))
    if not pending:
        state.pop("pending_agent_results", None)
    return changed
