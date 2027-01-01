# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Apply guarded post-processing decisions or report their preview counts."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from transbridge.application.translation.entry_alias import ai_entry_id

if TYPE_CHECKING:
    from ...converter.translation_entry import TranslationEntry
    from .base import PostProcessResult
    from .llm_refiner import RefineResult
    from .polisher import PolishResult
    from .review_decision import ArbiterDecision


@dataclass
class PostProcessExecutionResult:
    """后处理执行结果统计。"""

    passed: int = 0
    rejected: int = 0
    pending: int = 0
    errors: int = 0


def apply_decisions(
    entries: list[TranslationEntry],
    refine_results: dict[str, RefineResult],
    polish_results: dict[str, PolishResult],
    decisions: dict[str, ArbiterDecision],
    result: PostProcessResult,
    *,
    apply_changes: bool,
) -> PostProcessExecutionResult:
    counts = PostProcessExecutionResult()
    for index, entry in enumerate(entries):
        entry_id = ai_entry_id(entry)
        decision = decisions.get(entry_id)
        if not decision:
            continue
        if decision.verdict == "pass":
            if apply_changes:
                refined = refine_results.get(entry_id)
                polished = polish_results.get(entry_id)
                translation = (
                    (polished and polished.polished_translation)
                    or (refined and refined.refined_translation)
                    or entry.translation
                )
                if translation != entry.translation or entry.stage != 1:
                    entries[index] = replace(entry, translation=translation, stage=1)
            counts.passed += 1
        elif decision.verdict == "reject":
            if apply_changes and entry.stage != 0:
                entries[index] = replace(entry, stage=0)
            counts.rejected += 1
        elif decision.verdict == "pending":
            counts.pending += 1
            result.needs_review.append(entry_id)
    return counts


def finalize_review(entries, result, *, evidence, refine_results, polish_results, decisions, apply_changes, progress):
    """Guard incomplete evidence before writeback, including in preview reports."""
    evidence.check_issues(result.issues)
    decisions = evidence.guard_decisions(decisions)
    progress("execute", 0, len(entries), "执行裁决结果...")

    execution_result = apply_decisions(
        entries,
        refine_results,
        polish_results,
        decisions,
        result,
        apply_changes=apply_changes,
    )

    progress(
        "execute",
        len(entries),
        len(entries),
        f"执行完成：通过 {execution_result.passed}，打回 {execution_result.rejected}，待审 {execution_result.pending}",
    )

    result.execution_result = execution_result

    result.refine_results = refine_results if refine_results else None
    result.polish_results = polish_results if polish_results else None
    result.decisions = decisions if decisions else None
