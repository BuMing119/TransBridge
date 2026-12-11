# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable

from transbridge.application.contracts import Diagnostic, DiagnosticSeverity, ErrorCategory
from transbridge.application.security import SecretRedactor
from transbridge.application.translation.protected_syntax import protected_syntax_matches
from transbridge.application.translation.token_batching import StableContentBatcher
from transbridge.infra.token_counting import TiktokenContentTokenCounter

from ..postprocess_review import annotate_review, review_content
from ..postprocess_snapshot import PostProcessCandidate, PostProcessStageOutcome
from .llm_contract import PostProcessLlmError, PostProcessLlmPhase, PostProcessLlmPort, PostProcessLlmRequest


class LlmPostProcessStage:
    """Candidate-only refine/polish/arbitrate adapter over a PostProcessLlmPort."""

    def __init__(
        self,
        phase: PostProcessLlmPhase,
        port: PostProcessLlmPort,
        *,
        target_locale: str = "zh_CN",
        game_profile: str = "skyrim_se",
        base_url: str = "http://127.0.0.1",
        model: str = "fixture-model",
        max_tokens_per_batch: int | None = None,
        max_items: int | None = None,
        progress_callback: Callable[[int, int, str], None] | None = None,
        term_resolver: Callable[[PostProcessCandidate], dict[str, str]] | None = None,
    ) -> None:
        self.phase = phase.value
        self._phase = phase
        self._port = port
        self._target_locale = target_locale
        self._game_profile = game_profile
        self._base_url = base_url
        self._model = model
        self._progress = progress_callback
        self._term_resolver = term_resolver
        self._batcher = (
            StableContentBatcher(TiktokenContentTokenCounter(model), max_tokens_per_batch, max_items=max_items)
            if max_tokens_per_batch is not None
            else None
        )

    def __call__(self, candidates: tuple[PostProcessCandidate, ...]) -> PostProcessStageOutcome:
        if self._progress is not None:
            self._progress(0, len(candidates), "")
        if not candidates:
            return PostProcessStageOutcome(self.phase, candidates)
        if self._term_resolver is not None:
            candidates = tuple(
                candidate.with_report_details({
                    **dict(candidate.report_details),
                    "reference_terms": self._term_resolver(candidate),
                })
                for candidate in candidates
            )
        if self._batcher is None:
            outcome = self._apply_batch(candidates)
            if self._progress is not None:
                self._progress(len(candidates), len(candidates), "")
            return outcome
        plan = self._batcher.plan(
            candidates,
            key=lambda candidate: candidate.entry_key,
            content=review_content,
        )
        diagnostics: list[Diagnostic] = []
        updated: list[PostProcessCandidate] = []
        completed = 0
        for batch in plan.batches:
            outcome = self._apply_batch(batch.items)
            updated.extend(outcome.candidates)
            diagnostics.extend(outcome.diagnostics)
            completed += len(batch.items)
            if self._progress is not None:
                self._progress(completed, len(candidates), "")
        return PostProcessStageOutcome(self.phase, tuple(updated), tuple(diagnostics))

    def _apply_batch(self, candidates: tuple[PostProcessCandidate, ...]) -> PostProcessStageOutcome:
        request = PostProcessLlmRequest(
            self._phase,
            candidates[0].run_id,
            candidates,
            target_locale=self._target_locale,
            game_profile=self._game_profile,
            base_url=self._base_url,
            model=self._model,
        )
        try:
            response = self._port.apply(self._phase, request)
        except PostProcessLlmError as exc:
            diagnostic = Diagnostic(
                exc.code,
                SecretRedactor.default().redact_text(exc.safe_message),
                category=ErrorCategory.EXTERNAL,
                severity=DiagnosticSeverity.ERROR,
            )
            return PostProcessStageOutcome(self.phase, candidates, (diagnostic,))
        by_key = response.by_key()
        reviews_by_key = dict(response.review_details)
        updated: list[PostProcessCandidate] = []
        diagnostics: list[Diagnostic] = []
        for candidate in candidates:
            value = by_key.get(candidate.entry_key)
            if value is None:
                diagnostics.append(
                    Diagnostic(
                        "POSTPROCESS_RESPONSE_MISSING_KEY",
                        "The post-process service omitted a requested entry.",
                        category=ErrorCategory.EXTERNAL,
                        details=(("entry_key", candidate.entry_key.to_dict()),),
                    )
                )
                continue
            if not value:
                diagnostics.append(
                    Diagnostic(
                        "POSTPROCESS_EMPTY_VALUE",
                        "The post-process service returned an empty value.",
                        category=ErrorCategory.EXTERNAL,
                        details=(("entry_key", candidate.entry_key.to_dict()),),
                    )
                )
                continue
            reviewed = self._apply_value(candidate, value, diagnostics)
            updated.append(
                annotate_review(candidate, reviewed, reviews_by_key.get(candidate.entry_key, {}), self.phase, value)
            )
        return PostProcessStageOutcome(self.phase, tuple(updated), tuple(diagnostics))

    def _apply_value(
        self,
        candidate: PostProcessCandidate,
        value: str,
        diagnostics: list[Diagnostic],
    ) -> PostProcessCandidate:
        text = candidate.text if self._phase is PostProcessLlmPhase.ARBITRATE else value
        if not protected_syntax_matches(candidate.original, text):
            diagnostics.append(
                Diagnostic(
                    "POSTPROCESS_PROTECTED_SYNTAX_MISMATCH",
                    "The post-process result changed a placeholder or program tag.",
                    category=ErrorCategory.INPUT,
                    severity=DiagnosticSeverity.ERROR,
                    details=(("entry_key", candidate.entry_key.to_dict()),),
                )
            )
            return candidate.with_accepted(False)
        if self._phase is PostProcessLlmPhase.ARBITRATE:
            if value in ("pass", "reject", "pending"):
                if value != "pass":
                    diagnostics.append(
                        Diagnostic(
                            f"POSTPROCESS_{value.upper()}",
                            "An entry did not pass arbitration.",
                            category=ErrorCategory.INPUT,
                            severity=DiagnosticSeverity.WARNING,
                            details=(("entry_key", candidate.entry_key.to_dict()),),
                        )
                    )
                return candidate.with_accepted(value != "reject")
            diagnostics.append(
                Diagnostic(
                    "POSTPROCESS_VERDICT_INVALID",
                    "The post-process service returned an invalid verdict.",
                    category=ErrorCategory.EXTERNAL,
                    details=(("entry_key", candidate.entry_key.to_dict()),),
                )
            )
            return candidate
        return candidate.with_text(value, self.phase)
