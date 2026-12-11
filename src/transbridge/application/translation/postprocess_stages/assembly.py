# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from .llm_contract import PostProcessLlmPhase, PostProcessLlmPort
from .llm_stage import LlmPostProcessStage


def build_http_postprocess_stages(
    port: PostProcessLlmPort,
    *,
    target_locale: str = "zh_CN",
    game_profile: str = "skyrim_se",
    base_url: str = "http://127.0.0.1",
    model: str = "fixture-model",
) -> tuple[LlmPostProcessStage, LlmPostProcessStage, LlmPostProcessStage]:
    """Refine -> polish -> arbitrate chain over one controlled LLM port."""
    return (
        LlmPostProcessStage(
            PostProcessLlmPhase.REFINE,
            port,
            target_locale=target_locale,
            game_profile=game_profile,
            base_url=base_url,
            model=model,
        ),
        LlmPostProcessStage(
            PostProcessLlmPhase.POLISH,
            port,
            target_locale=target_locale,
            game_profile=game_profile,
            base_url=base_url,
            model=model,
        ),
        LlmPostProcessStage(
            PostProcessLlmPhase.ARBITRATE,
            port,
            target_locale=target_locale,
            game_profile=game_profile,
            base_url=base_url,
            model=model,
        ),
    )
