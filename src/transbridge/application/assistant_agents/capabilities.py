# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exact child permissions. A parent's loaded namespaces are never grants."""

from dataclasses import dataclass

QUERY_NAMES = frozenset({"query_scoped_entries", "read_entries", "lookup_terminology", "read_dialogue_context"})
DELEGATE = "delegate_agents"
FINISH = "finish_agent"
READ_AGENT = "read_agent_result"
CANCEL_AGENT = "cancel_agent"
SEND_MESSAGE = "send_message"
RESUME_AGENT = "resume_agent"
AGENT_STARTS = frozenset({DELEGATE, RESUME_AGENT})
AGENT_CONTROLS = AGENT_STARTS | {READ_AGENT, CANCEL_AGENT, SEND_MESSAGE}
INTERNAL_TOOLS = QUERY_NAMES | AGENT_CONTROLS | {FINISH}


@dataclass(frozen=True)
class SkillSnapshot:
    name: str
    version: str
    prompt: str
    required: tuple[str, ...]
    allowed: tuple[str, ...] | None


def resolve_capabilities(*, requested, parent, available, skills=(), template=None) -> frozenset[str]:
    requested = frozenset(requested)
    effective = QUERY_NAMES.intersection(parent, available, requested)
    if requested != effective:
        raise ValueError("申请了未授权或不可用的查询")
    if template is not None:
        effective = effective.intersection(template)
    for skill in skills:
        if skill.allowed is not None:
            effective = effective.intersection(skill.allowed)
    if not effective or any(not effective.issuperset(skill.required) for skill in skills):
        raise ValueError("查询授权为空或缺少技能所需工具")
    return effective
