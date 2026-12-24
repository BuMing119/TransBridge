# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Freeze a run's authorized template, skill instructions and chosen provider."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace

from transbridge.application.assistant_agents.capabilities import SkillSnapshot
from transbridge.application.assistant_agents.models import AgentTask
from transbridge.application.assistant_agents.options import AgentOptionError
from transbridge.application.translation.ai_request_budget import AiRequestBudget

from ..context_budget import ContextBudget
from .agent_models import AgentModels
from .agent_templates import AgentTemplates
from .service_budget import ServiceBudget
from .skill_resolver import resolve_skills


@dataclass(frozen=True)
class AgentOptions:
    task: AgentTask
    skills: tuple[SkillSnapshot, ...]
    capabilities: frozenset[str]
    template_version: str
    config_revision: int
    model_name: str = field(repr=False)
    window: ContextBudget
    client_factory: Callable = field(repr=False)
    outbound: AiRequestBudget | ServiceBudget
    require_current: Callable[[], None] = field(repr=False)


def resolve_options(
    task: AgentTask,
    *,
    parent,
    available,
    templates: AgentTemplates | None,
    models: AgentModels | None,
    window: ContextBudget | None,
    client_factory,
    outbound: AiRequestBudget,
) -> AgentOptions:
    template = None
    if task.template:
        if templates is None:
            raise AgentOptionError("调查模板功能未启用。")
        template = templates.resolve(task.template)
        if template.service_id and task.service_id and template.service_id != task.service_id:
            raise AgentOptionError("指定的模型服务与调查模板不符。")
        task = replace(
            task,
            skills=tuple(dict.fromkeys((*template.skills, *task.skills))),
            service_id=template.service_id or task.service_id,
        )
    skills, names = resolve_skills(
        task,
        parent=parent,
        available=available,
        template=template.allowed if template else None,
    )

    model = None
    if not task.service_id and models is not None and models.default_service_id:
        task = replace(task, service_id=models.default_service_id)
    if task.service_id:
        if models is None:
            raise AgentOptionError("按任务选择调查模型的功能未启用。")
        model = models.resolve(task.service_id, outbound=outbound)
    elif window is None or client_factory is None:
        raise AgentOptionError("调查模型服务未配置。")

    def require_current():
        if template is not None:
            current = templates.resolve(template.name)
            if current.allowed is not None and not names.issubset(current.allowed):
                raise AgentOptionError("调查模板的工具授权已收窄。")
            if current.service_id and current.service_id != task.service_id:
                raise AgentOptionError("调查模板允许的模型服务已变化。")
        if model is not None:
            model.require_current()

    return AgentOptions(
        task=task,
        skills=skills,
        capabilities=names,
        template_version=template.version if template else "",
        config_revision=model.config_revision if model else 0,
        model_name=model.model_name if model else "",
        window=model.window if model else window,
        client_factory=model.client_factory if model else client_factory,
        outbound=model.outbound if model else outbound,
        require_current=require_current,
    )
