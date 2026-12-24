# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Authorize one exact cancellation without exposing any other TaskRuntime job."""

from transbridge.application.assistant_agents.capabilities import CANCEL_AGENT
from transbridge.application.contracts import JobRef
from transbridge.application.tasks import OwnerRef, TaskAccessError, TransitionError

from .admission import validate_turn
from .agent_access import require_agent_access
from .control_results import control_request
from .models import RequestError
from .task_controls import request_task_control


def cancel_agent(service, context, admission, arguments):
    if set(arguments) != {"run_id"} or not isinstance(arguments["run_id"], str):
        raise RequestError("REQUEST_PROTOCOL_INVALID", "停止调查需要唯一的运行标识")
    run_id = arguments["run_id"]
    with service.serialized(context), service.scheduler.serialized():
        state = service.state(context)
        request = control_request(service, context, admission, state)
        validate_turn(request, admission, tool_name=CANCEL_AGENT, scheduler=service.scheduler)
        dispatch = require_agent_access(service, context, request.request_id, run_id, state=state)
        if not request.source_message_ids or dispatch.status != "running":
            raise RequestError("REQUEST_STATE_CHANGED", "无可停止的调查")
        source = request.source_message_ids[-1]
        text = service.input_content(context, source).strip()
        if text not in {f"停止调查 {run_id}", f"取消调查 {run_id}"}:
            raise RequestError("REQUEST_PROTOCOL_INVALID", "请在任务中心指定调查，或明确输入「停止调查 运行标识」")
        actor = OwnerRef(
            context.owner_id, "smart-assistant", context.project_id, context.variant_id, context.session_id
        )
        ref = JobRef(dispatch.job_id, context.owner_id, run_id)
        try:
            request_task_control(service, service.agent_runtime.tasks)(ref, actor, "cancel")
        except (TaskAccessError, TransitionError) as exc:
            raise RequestError("REQUEST_STATE_CHANGED", "调查控制状态已改变，请核对任务中心") from exc
        return {"run_id": run_id, "cancel_requested": True}
