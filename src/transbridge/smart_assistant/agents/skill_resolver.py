# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Freeze a single admission's skill constraints, independent of manual launch."""

from transbridge.application.assistant_agents.capabilities import SkillSnapshot, resolve_capabilities

from ..skills.skill_registry import SkillRegistry


def resolve_skills(task, *, parent, available, template=None, registry=SkillRegistry):
    snapshots = []
    for name in task.skills:
        skill = registry.get(name)
        if skill is None or not skill.enabled or not isinstance(skill.prompt_template, str):
            raise ValueError(f"技能不可用: {name}")
        allowed = tuple(skill.allowed_tools) if skill.allowed_declared or skill.allowed_tools else None
        snapshots.append(
            SkillSnapshot(name, skill.version, skill.prompt_template, tuple(skill.required_tools), allowed)
        )
    capabilities = resolve_capabilities(
        requested=task.tools,
        parent=parent,
        available=available,
        skills=snapshots,
        template=template,
    )
    return tuple(snapshots), capabilities
