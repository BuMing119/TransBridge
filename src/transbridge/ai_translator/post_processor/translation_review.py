# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Configure and run quality review on the committed entries of a translation run."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from transbridge.application.contracts import RequestContext
from transbridge.application.io.publish import ImmediateCommitGuard
from transbridge.application.io.stage_policy import StagePolicy
from transbridge.application.translation import (
    CheckerStage,
    FilesystemPostProcessCheckpointPort,
    FilesystemTranslationCheckpointPort,
    LlmClientPostProcessPort,
    LlmPostProcessStage,
    PostProcessExecutionService,
    PostProcessLlmPhase,
    PostProcessWorkload,
    ProofreadStage,
)
from transbridge.application.translation.ai_execution_profile import normalize_postprocess_strategy
from transbridge.application.translation.postprocess import PostProcessCandidate, PostProcessStagePort
from transbridge.application.translation.postprocess_execution import PostProcessExecutionResult
from transbridge.application.translation.postprocess_progress import PostProcessProgress
from transbridge.application.translation.postprocess_resume import ExecutionPostProcessCheckpoint
from transbridge.config.paths import task_run_directory, translation_progress_root

from .post_processor import PostProcessorConfig, default_detection_checkers

if TYPE_CHECKING:
    from transbridge.ai_translator.term_database import TermDatabaseManager
    from transbridge.application.io.mutation import CollectionMutationPort
    from transbridge.application.translation.proofread_checkpoint import ProofreadCheckpoint
    from transbridge.application.translation.workload_models import TranslationInput
    from transbridge.config.llm import LLMConfig
    from transbridge.infra.llm_client import LLMClient


def translation_review_stages(
    config: LLMConfig,
    *,
    client: LLMClient,
    term_manager: TermDatabaseManager | None,
    max_output_tokens: int,
    progress: PostProcessProgress,
    proofread_checkpoint: ProofreadCheckpoint | None,
) -> Iterator[tuple[str, PostProcessStagePort]]:
    """Keep persisted phase names alongside the stages that produce them."""

    def resolve_terms(candidate: PostProcessCandidate) -> dict[str, str]:
        if term_manager is None or not candidate.original:
            return {}
        contextual = getattr(term_manager, "match_terms_for_entry", None)
        if callable(contextual):
            return contextual(candidate)
        return term_manager.match_terms([candidate.original], context=term_manager.lookup_context_for_entry(candidate))

    if normalize_postprocess_strategy(getattr(config, "pp_strategy", "proofread")) == "proofread":
        yield (
            "proofread",
            ProofreadStage(
                client,
                term_resolver=resolve_terms,
                target_locale=config.target_lang,
                game_profile=config.game_profile,
                polish_level=config.pp_polish_level,
                model=config.model,
                max_tokens_per_batch=config.max_tokens_per_batch,
                refinement_batch_size=max(1, int(getattr(config, "pp_refinement_batch_size", 5))),
                max_output_tokens=max_output_tokens,
                max_workers=config.max_concurrent,
                progress_callback=progress.for_phase("proofread"),
                event_callback=progress.event,
                checkpoint=proofread_checkpoint,
            ),
        )
        return

    review = PostProcessorConfig.from_llm_config(config)
    for phase, checker in default_detection_checkers(review, term_manager=term_manager, llm_client=client):
        options = (
            {"model": config.model, "max_tokens_per_batch": config.max_tokens_per_batch}
            if phase == "quality_gate"
            else {}
        )
        yield phase, CheckerStage(phase, checker, progress_callback=progress.for_phase(phase), **options)

    port = LlmClientPostProcessPort(client, max_output_tokens=max_output_tokens)
    for enabled, phase, name, size in (
        (review.enable_refinement, PostProcessLlmPhase.REFINE, "refinement", review.refinement_batch_size),
        (review.enable_polish, PostProcessLlmPhase.POLISH, "polish", review.polish_batch_size),
        (review.enable_llm_arbitration, PostProcessLlmPhase.ARBITRATE, "arbitration", review.arbitration_batch_size),
    ):
        if enabled:
            yield (
                name,
                LlmPostProcessStage(
                    phase,
                    port,
                    term_resolver=resolve_terms,
                    target_locale=config.target_lang,
                    game_profile=config.game_profile,
                    base_url=config.base_url,
                    model=config.model,
                    max_tokens_per_batch=config.max_tokens_per_batch,
                    max_items=size,
                    progress_callback=progress.for_phase(name),
                ),
            )


def execute_translation_review(
    stages: tuple[tuple[str, PostProcessStagePort], ...],
    *,
    inputs: tuple[TranslationInput, ...],
    collection: CollectionMutationPort,
    run_id: str,
    model: str,
    checkpoint_root: Path | None,
    identity: str | None,
    settings: str | None,
    is_cancelled: Callable[[], bool],
) -> PostProcessExecutionResult:
    root = checkpoint_root or task_run_directory(translation_progress_root(), run_id)
    names = tuple(name for name, _ in stages)
    if identity is None:
        checkpoint = FilesystemPostProcessCheckpointPort(root / "postprocess")
    else:
        checkpoint = ExecutionPostProcessCheckpoint(
            root / "postprocess", run_id=run_id, identity=identity, settings=settings, entries=inputs, stages=names
        )
    workload = PostProcessWorkload(
        tuple(stage for _, stage in stages),
        stage_policy=StagePolicy(),
        stage_names=names,
        checkpoint_port=checkpoint,
        settings_fingerprint=settings,
        auto_resume=identity is not None,
    )
    return PostProcessExecutionService(workload).execute(
        run_id=run_id,
        entries=inputs,
        collection=collection,
        context=RequestContext(
            "legacy-auto-translator",
            run_id=run_id,
            permissions=frozenset({"entry.translation.write", "entry.stage.write"}),
        ),
        commit_guard=ImmediateCommitGuard(run_id, active=lambda: not is_cancelled()),
        commit_checkpoint=FilesystemTranslationCheckpointPort(root / "postprocess-commit"),
        is_cancelled=is_cancelled,
        run_spec_summary={"source": "auto-translator", "model": model},
    )
