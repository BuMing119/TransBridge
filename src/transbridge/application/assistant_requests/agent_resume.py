# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Authorize one new investigation from a verified result, never revive an old job."""

from dataclasses import dataclass

from transbridge.application.assistant_agents.models import AgentTask
from transbridge.application.assistant_agents.options import AgentOptionError

from .agent_access import require_agent_access
from .agent_messages import message_sources
from .agent_results import verified_material
from .agent_routing import continue_command
from .models import Delegation


@dataclass(frozen=True)
class Continuation:
    run_id: str
    source: str
    grant: Delegation
    task: AgentTask
    material: dict

    def check_options(self, *, scope_ref, task, template_version, config_revision):
        if (
            scope_ref != self.grant.scope_ref
            or task != self.task
            or template_version != self.grant.template_version
            or config_revision != self.grant.config_revision
        ):
            raise AgentOptionError("调查范围、模板或模型配置已变化，请重新发起调查。")


def validate_source(request, source):
    if (
        not source
        or not request.source_message_ids
        or request.source_message_ids[-1] != source
        or any(d.delegation and d.delegation.resume_source == source for d in request.dispatches)
    ):
        raise AgentOptionError("继续调查需要新的明确用户指令。")


def continuation_for(service, context, request, arguments):
    runtime = getattr(service, "agent_runtime", None)
    if not getattr(runtime, "resume_enabled", False) or not runtime.enabled:
        raise AgentOptionError("继续调查功能未开启。")
    if (
        set(arguments) != {"run_id", "version"}
        or not isinstance(arguments["run_id"], str)
        or type(arguments["version"]) is not int
    ):
        raise AgentOptionError("继续调查需要指定原运行和结果版本。")
    run_id = arguments["run_id"]
    source = request.source_message_ids[-1] if request.source_message_ids else ""
    validate_source(request, source)
    previous = require_agent_access(service, context, request.request_id, run_id)
    if previous.status not in {"completed", "partial"} or previous.last_sequence != arguments["version"]:
        raise AgentOptionError("原调查尚未完成或没有可继续的有效版本。")
    if source not in message_sources(request, service.state(context)) or service.input_content(
        context, source
    ).strip() != continue_command(run_id):
        raise AgentOptionError("请明确输入「继续调查 运行标识」，暂停中的任务请使用任务中心恢复。")
    data = verified_material(service, context, request.request_id, run_id, previous.last_sequence)
    if not data["findings"]:
        raise AgentOptionError("原调查没有可核验的材料。")
    grant = previous.delegation
    task = AgentTask(
        grant.goal,
        previous.execution.item_ids,
        grant.tools,
        grant.skills,
        output=grant.output,
        template=grant.template,
        service_id=grant.service_id,
    )
    # Carry only conclusions and gaps. No prior evidence IDs, approvals or tool messages.
    material = {
        "findings": [{k: f[k] for k in ("reason", "suggestion") if k in f} for f in data["findings"]],
        "gaps": data.get("gaps", []),
        "version": previous.last_sequence,
    }
    return Continuation(run_id, source, grant, task, material)
