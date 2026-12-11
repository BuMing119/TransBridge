# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from transbridge.application.contracts import Diagnostic, DiagnosticSeverity, ErrorCategory
from transbridge.application.translation.token_batching import StableContentBatcher
from transbridge.infra.token_counting import TiktokenContentTokenCounter

from ..postprocess_review import with_detected_issues
from ..postprocess_snapshot import PostProcessCandidate, PostProcessStageOutcome


class CheckerStage:
    """Candidate DTO adapter around one legacy BaseChecker."""

    def __init__(
        self,
        phase: str,
        checker: Any,
        *,
        model: str = "",
        max_tokens_per_batch: int | None = None,
        progress_callback: Callable[[int, int, str], None] | None = None,
    ) -> None:
        self.phase = phase
        self._checker = checker
        self._progress = progress_callback
        self._batcher = (
            StableContentBatcher(TiktokenContentTokenCounter(model), max_tokens_per_batch, max_items=1)
            if max_tokens_per_batch is not None
            else None
        )

    def __call__(self, candidates: tuple[PostProcessCandidate, ...]) -> PostProcessStageOutcome:
        diagnostics: list[Diagnostic] = []
        updated: list[PostProcessCandidate] = []
        if self._progress is not None:
            self._progress(0, len(candidates), "")
        if self._batcher is not None:
            plan = self._batcher.plan(
                candidates,
                key=lambda candidate: candidate.entry_key,
                content=lambda candidate: (candidate.original, candidate.text, candidate.context),
            )
            candidates = plan.items
        for index, candidate in enumerate(candidates, 1):
            view = _EntryView(candidate)
            try:
                found = self._checker.check(view)
            except Exception as exc:  # legacy checkers must never escape
                diagnostics.append(
                    Diagnostic(
                        "POSTPROCESS_CHECK_FAILED",
                        "A post-process checker failed.",
                        category=ErrorCategory.INTERNAL,
                        severity=DiagnosticSeverity.ERROR,
                        details=(("error_type", type(exc).__name__),),
                    )
                )
                found = ()
            updated.append(with_detected_issues(candidate, list(found)))
            for issue in found:
                diagnostics.append(
                    Diagnostic(
                        issue.issue_type.upper() or "POSTPROCESS_ISSUE",
                        issue.message,
                        category=ErrorCategory.EXTERNAL
                        if getattr(issue, "execution_failed", False)
                        else ErrorCategory.INPUT,
                        severity=(
                            DiagnosticSeverity.ERROR
                            if getattr(issue, "execution_failed", False)
                            else DiagnosticSeverity.WARNING
                        ),
                        details=(("entry_key", candidate.entry_key.to_dict()),),
                    )
                )
            if self._progress is not None:
                self._progress(index, len(candidates), "")
        return PostProcessStageOutcome(self.phase, tuple(updated), tuple(diagnostics))


class _EntryView:
    """Minimal read-only view providing the explicit fields legacy checkers read."""

    def __init__(self, candidate: PostProcessCandidate) -> None:
        self.entry_id = candidate.entry_key.local_key
        self.id = candidate.entry_key.local_key
        self.key = candidate.entry_key
        self.original = candidate.original
        self.translation = candidate.text
        self.context = candidate.context
        self.stage = candidate.stage
        self.report_details = candidate.report_details
        self.terminology_plugin_id = candidate.terminology_plugin_id
