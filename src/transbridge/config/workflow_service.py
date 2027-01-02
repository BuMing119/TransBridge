# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Choose the text provider for a detached translation workflow."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .llm import LLMConfig

CODEX_MAX_CONCURRENT = 2


def translation_concurrency(config: object) -> int:
    """Bound the shared workflow budget before any prompt is finalized."""
    limit = getattr(config, "max_concurrent", 1)
    if getattr(config, "provider", None) == "codex" and type(limit) is int:
        return min(limit, CODEX_MAX_CONCURRENT)
    return limit


def apply_codex_translation(config: LLMConfig) -> None:
    """Detach API settings before handing this task to the local agent."""
    # Keep an old task's model only for its signed recovery identity.
    if config.provider != "codex":
        config.model = ""
    config.provider = "codex"
    config.api_key = config.base_url = ""
    config.max_concurrent = translation_concurrency(config)


def workflow_config(config: LLMConfig, *, agent: str | None = None) -> LLMConfig:
    """Apply the one-shot selection after profile overlays, never to the saved API."""
    execution = config.copy_for_execution()
    if agent is not None and agent != "codex":
        raise ValueError("不支持此临时 Agent。")
    if agent == "codex" or execution.provider == "codex":
        apply_codex_translation(execution)
    return execution
