# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Freeze a run's authorized skill instructions and chosen provider."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace

from transbridge.application.assistant_agents.capabilities import SkillSnapshot
from transbridge.application.assistant_agents.models import AgentTask
from transbridge.application.assistant_agents.options import AgentOptionError
from transbridge.application.translation.ai_request_budget import AiRequestBudget

from ..context_budget import ContextBudget
from .agent_models import AgentModels, ModelSelection
from .service_budget import ServiceBudget
from .skill_resolver import resolve_skills


@dataclass(frozen=True)
class AgentOptions:
    task: AgentTask
    skills: tuple[SkillSnapshot, ...]
    capabilities: frozenset[str]
    config_revision: int
    model_name: str = field(repr=False)
    window: ContextBudget
    client_factory: Callable = field(repr=False)
    outbound: AiRequestBudget | ServiceBudget
    require_current: Callable[[], None] = field(repr=False)
    display_name: str = ""


def resolve_options(
    task: AgentTask,
    *,
    parent,
    available,
    models: AgentModels | None,
    window: ContextBudget | None,
    client_factory,
    outbound: AiRequestBudget,
    selection: ModelSelection | None = None,
) -> AgentOptions:
    skills, names = resolve_skills(task, parent=parent, available=available)

    model = selection
    if not task.service_id and models is not None and models.default_service_id:
        task = replace(task, service_id=models.default_service_id)
    if model is None and task.service_id:
        if models is None:
            raise AgentOptionError("按任务选择调查模型的功能未启用。")
        model = models.resolve(task.service_id, outbound=outbound)
    elif model is None and (window is None or client_factory is None):
        raise AgentOptionError("调查模型服务未配置。")

    def require_current():
        if model is not None:
            model.require_current()

    return AgentOptions(
        task=task,
        skills=skills,
        capabilities=names,
        config_revision=model.config_revision if model else 0,
        model_name=model.model_name if model else "",
        window=model.window if model else window,
        client_factory=model.client_factory if model else client_factory,
        outbound=model.outbound if model else outbound,
        require_current=require_current,
        display_name=model.display_name if model else "",
    )
