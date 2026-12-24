# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Task proposals have no authority. Only the application issues run identities."""

from dataclasses import dataclass

from .capabilities import SkillSnapshot


@dataclass(frozen=True)
class AgentTask:
    goal: str
    item_ids: tuple[str, ...]
    tools: tuple[str, ...]
    skills: tuple[str, ...] = ()
    material_refs: tuple[str, ...] = ()
    output: str = ""
    template: str = ""
    service_id: str = ""


@dataclass(frozen=True)
class AgentRun:
    request_id: str
    revision: int
    dispatch_id: str
    run_id: str
    task: AgentTask
    capabilities: frozenset[str]
    skills: tuple[SkillSnapshot, ...] = ()
    template_version: str = ""
    config_revision: int = 0


@dataclass(frozen=True)
class AgentResult:
    status: str
    findings: tuple[dict, ...] = ()
    gaps: tuple[str, ...] = ()
    coverage: dict | None = None
