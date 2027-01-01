# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Authorize one new investigation from a verified result, never revive an old job."""

from dataclasses import dataclass, replace

from transbridge.application.assistant_agents.models import AgentTask
from transbridge.application.assistant_agents.options import AgentOptionError

from .agent_access import require_agent_access
from .agent_messages import action_sources, read_source
from .agent_results import verified_material
from .models import Delegation


@dataclass(frozen=True)
class Continuation:
    run_id: str
    source: str
    grant: Delegation
    task: AgentTask
    material: dict
    service_id: str = ""

    def check_options(self, *, scope_ref, task, config_revision):
        if self.service_id:
            task = replace(task, service_id=self.task.service_id)
        if (
            scope_ref != self.grant.scope_ref
            or task != self.task
            or (not self.service_id and config_revision != self.grant.config_revision)
        ):
            raise AgentOptionError("检查范围或模型配置已变化，请重新核对。")


def validate_source(request, source):
    if (
        not source
        or not request.source_message_ids
        or request.source_message_ids[-1] != source
        or any(d.delegation and d.delegation.resume_source == source for d in request.dispatches)
    ):
        raise AgentOptionError("请说明要重新检查哪一项。")


def recheck_target(request, state):
    source = request.source_message_ids[-1] if request.source_message_ids else ""
    if not source or any(d.delegation and d.delegation.resume_source == source for d in request.dispatches):
        return None
    _, matches = action_sources(request, state, "recheck").get(source, (None, ()))
    if len(matches) != 1:
        return None
    proposed = matches[0][0]["investigation"]
    return {key: proposed[key] for key in ("run_id", "version")}


def continuation_for(service, context, request, arguments):
    runtime = getattr(service, "agent_runtime", None)
    if not getattr(runtime, "resume_enabled", False) or not runtime.enabled:
        raise AgentOptionError("当前无法追加检查。")
    if (
        set(arguments) - {"service_id"} != {"run_id", "version"}
        or (
            "service_id" in arguments
            and (
                not isinstance(arguments["service_id"], str)
                or not arguments["service_id"].strip()
                or getattr(runtime, "models", None) is None
            )
        )
        or not isinstance(arguments["run_id"], str)
        or type(arguments["version"]) is not int
    ):
        raise AgentOptionError("无法核对原检查或所选模型。")
    run_id = arguments["run_id"]
    source = request.source_message_ids[-1] if request.source_message_ids else ""
    validate_source(request, source)
    state = service.state(context)
    if recheck_target(request, state) != {"run_id": run_id, "version": arguments["version"]}:
        raise AgentOptionError("请说明要重新检查哪一项。")
    sources = action_sources(request, state, "recheck")
    read_source(service, context, sources, source)
    _, ((directive, _),) = sources[source]
    parent_id = directive["target_id"]
    previous = require_agent_access(service, context, parent_id, run_id, state=state)
    if previous.execution.request_revision != directive["expected_revision"]:
        raise AgentOptionError("原检查已变化，请重新核对。")
    if previous.status not in {"completed", "partial"} or previous.last_sequence != arguments["version"]:
        raise AgentOptionError("原调查尚未完成或没有可继续的有效版本。")
    data = verified_material(service, context, parent_id, run_id, previous.last_sequence)
    if not data["findings"]:
        raise AgentOptionError("原调查没有可核验的材料。")
    grant = previous.delegation
    task = AgentTask(
        grant.goal,
        previous.execution.item_ids if parent_id == request.request_id else tuple(i.item_id for i in request.items),
        grant.tools,
        grant.skills,
        output=grant.output,
        service_id=grant.service_id,
    )
    # Carry only conclusions and gaps. No prior evidence IDs, approvals or tool messages.
    material = {
        "findings": [{k: f[k] for k in ("reason", "suggestion") if k in f} for f in data["findings"]],
        "gaps": data.get("gaps", []),
        "version": previous.last_sequence,
    }
    return Continuation(run_id, source, grant, task, material, arguments.get("service_id", ""))
