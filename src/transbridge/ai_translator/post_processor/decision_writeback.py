# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Apply guarded post-processing decisions or report their preview counts."""

from __future__ import annotations

from dataclasses import dataclass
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
    for entry in entries:
        entry_id = ai_entry_id(entry)
        decision = decisions.get(entry_id)
        if not decision:
            continue
        if decision.verdict == "pass":
            if apply_changes:
                refined = refine_results.get(entry_id)
                polished = polish_results.get(entry_id)
                if polished and polished.polished_translation:
                    entry.translation = polished.polished_translation
                elif refined and refined.refined_translation:
                    entry.translation = refined.refined_translation
                entry.stage = 1
            counts.passed += 1
        elif decision.verdict == "reject":
            if apply_changes:
                entry.stage = 0
            counts.rejected += 1
        elif decision.verdict == "pending":
            counts.pending += 1
            result.needs_review.append(entry_id)
    return counts
