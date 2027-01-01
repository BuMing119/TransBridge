# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Authorize one exact cancellation without exposing any other TaskRuntime job."""

from transbridge.application.assistant_agents.capabilities import CANCEL_AGENT
from transbridge.application.contracts import JobRef
from transbridge.application.tasks import OwnerRef, TaskAccessError, TransitionError

from .admission import validate_turn
from .agent_access import require_agent_access
from .agent_messages import action_sources, read_source
from .control_results import control_request
from .models import RequestError
from .task_controls import request_task_control


def control_investigation(service, context, request_id, source, proposed, *, command=None):
    run_id, action = proposed["run_id"], proposed["action"]
    with service.serialized(context):
        state = service.state(context)
        dispatch = require_agent_access(service, context, request_id, run_id, state=state)
        request = next(r for r in service.requests(state) if r.request_id == request_id)
        read_source(service, context, action_sources(request, state, action, dispatch), source)
        controls = state.get("agent_controls", {}).get(run_id, {})
        if not command and (controls.get("unconfirmed") or controls.get("pending")):
            raise RequestError("REQUEST_STATE_CHANGED", "请先核对任务状态。")
        if command and controls.get("pending") != {"command": command, "action": action}:
            raise RequestError("REQUEST_STATE_CHANGED", "这项操作已处理或失效。")
        if dispatch.status != "running" or controls.get("cancelled"):
            raise RequestError("REQUEST_STATE_CHANGED", "检查已结束或正在停止。")
        if action == "resume" and not controls.get("paused"):
            raise RequestError("REQUEST_STATE_CHANGED", "这项检查没有单独暂停。")
        actor = OwnerRef(
            context.owner_id, "smart-assistant", context.project_id, context.variant_id, context.session_id
        )
        ref = JobRef(dispatch.job_id, context.owner_id, run_id)
        try:
            tasks = service.agent_runtime.tasks
            snapshot = tasks.get(ref, actor)
            if snapshot.is_terminal:
                raise RequestError("REQUEST_STATE_CHANGED", "检查已经结束。")
            request_task_control(service, tasks)(ref, actor, action, expected_revision=snapshot.revision)
        except (TaskAccessError, TransitionError) as exc:
            raise RequestError("REQUEST_STATE_CHANGED", "调查控制状态已改变，请核对任务中心") from exc


def cancel_agent(service, context, admission, arguments):
    if set(arguments) != {"run_id"} or not isinstance(arguments["run_id"], str):
        raise RequestError("REQUEST_PROTOCOL_INVALID", "请指定要停止的检查。")
    with service.serialized(context), service.scheduler.serialized():
        request = control_request(service, context, admission, service.state(context))
        validate_turn(request, admission, tool_name=CANCEL_AGENT, scheduler=service.scheduler)
        source = request.source_message_ids[-1] if request.source_message_ids else ""
        control_investigation(service, context, request.request_id, source, {**arguments, "action": "cancel"})
        return {"run_id": arguments["run_id"], "cancel_requested": True}
