# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Choose the text provider for a detached business workflow, never for a tool conversation."""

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


def apply_codex_translation(config: LLMConfig, model: str) -> None:
    """Pin this execution to Codex without handing it the API endpoint or key."""
    config.provider = "codex"
    config.model = model
    config.api_key = config.base_url = ""
    config.workflow_codex_model = ""
    config.max_concurrent = translation_concurrency(config)


def workflow_config(config: LLMConfig, *, allow_incomplete: bool = False) -> LLMConfig:
    """Resolve the provider after profile overlays. Drafts may defer a missing model to preflight."""
    execution = config.copy_for_execution()
    model = getattr(execution, "workflow_codex_model", "")
    if execution.provider == "codex":
        model = execution.model
    elif model == "":
        return execution
    if not isinstance(model, str) or not model.strip() or not model.isprintable():
        if not allow_incomplete:
            raise ValueError("请在 AI 服务中选择有效的 Codex 模型。")
        model = ""
    apply_codex_translation(execution, model.strip())
    return execution
