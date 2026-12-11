# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Immutable post-processing candidate pipeline and canonical reports.

The legacy GUI processor still contains UI-oriented adapters.  This module is
the application boundary used by new entrypoints: stages only receive and
return candidates, while a caller owns the single guarded collection commit.

A run may persist an atomic post-process checkpoint after every completed
stage; resuming from a checkpoint replays no LLM calls for already completed
stages.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
import logging
import time
from typing import Any

from transbridge.application.contracts import (
    Diagnostic,
    DiagnosticSeverity,
    ErrorCategory,
    OperationCounts,
    OperationOutcome,
    OperationResult,
)
from transbridge.application.io import EntryKey, EntryRevision, StageOperation, StagePolicyPort
from transbridge.application.security import diagnostic_exception_text

from .postprocess_checkpoint import (
    PostProcessCheckpoint,
    PostProcessCheckpointPort,
    checkpoint_entry_from_candidate,
)
from .postprocess_snapshot import (
    PostProcessCandidate,
    PostProcessRunResult,
    PostProcessStageOutcome,
    PostProcessStagePort,
    ReportSnapshot,
)
from .workload_models import TranslationInput, translation_input_fingerprint

logger = logging.getLogger(__name__)


class PostProcessWorkload:
    """Run candidate-only stages and return a commit-ready canonical snapshot."""

    def __init__(
        self,
        stages: tuple[PostProcessStagePort, ...],
        *,
        stage_policy: StagePolicyPort,
        stage_names: tuple[str, ...] | None = None,
        checkpoint_port: PostProcessCheckpointPort | None = None,
        settings_fingerprint: str | None = None,
        auto_resume: bool = False,
    ) -> None:
        if stage_names is not None and len(stage_names) != len(stages):
            raise ValueError("post-process stage names must match the number of stages")
        self._stages = stages
        self._stage_policy = stage_policy
        self._stage_names = stage_names or tuple(f"stage_{index}" for index in range(len(stages)))
        self._checkpoint_port = checkpoint_port
        self._settings_fingerprint = settings_fingerprint
        self._auto_resume = auto_resume

    def run(
        self,
        run_id: str,
        entries: tuple[TranslationInput, ...],
        *,
        is_cancelled: Callable[[], bool] = lambda: False,
        owner_id: str = "",
        expected_revisions: Mapping[EntryKey, EntryRevision] | None = None,
        resume_after_phase: str | None = None,
        run_spec_summary: Mapping[str, Any] | None = None,
    ) -> OperationResult[ReportSnapshot]:
        """Compatibility API returning only the canonical operation contract."""
        return self.run_with_snapshot(
            run_id,
            entries,
            is_cancelled=is_cancelled,
            owner_id=owner_id,
            expected_revisions=expected_revisions,
            resume_after_phase=resume_after_phase,
            run_spec_summary=run_spec_summary,
        ).operation_result

    def run_with_snapshot(
        self,
        run_id: str,
        entries: tuple[TranslationInput, ...],
        *,
        is_cancelled: Callable[[], bool] = lambda: False,
        owner_id: str = "",
        expected_revisions: Mapping[EntryKey, EntryRevision] | None = None,
        resume_after_phase: str | None = None,
        run_spec_summary: Mapping[str, Any] | None = None,
    ) -> PostProcessRunResult:
        input_fingerprint = translation_input_fingerprint(entries)
        if resume_after_phase is None and self._auto_resume and self._checkpoint_port is not None:
            saved = self._checkpoint_port.load(run_id)
            if saved is not None and saved.completed_phases:
                saved.validate(owner_id=owner_id, input_fingerprint=input_fingerprint)
                if self._settings_fingerprint is None or saved.settings_fingerprint != self._settings_fingerprint:
                    raise ValueError("post-process checkpoint settings do not match this workload")
                if self._stage_names[: len(saved.completed_phases)] != saved.completed_phases:
                    raise ValueError("post-process checkpoint stages do not match this workload")
                resume_after_phase = saved.completed_phases[-1]
        checkpoint = self._resume_checkpoint(run_id, owner_id, input_fingerprint, resume_after_phase)

        candidates: list[PostProcessCandidate] = []
        diagnostics: list[Diagnostic] = []
        conflicts = 0
        for entry in entries:
            decision = self._stage_policy.evaluate(
                entry.stage, entry.translation, StageOperation.AI, original=entry.original
            )
            if decision.include_ai:
                revision_ok = expected_revisions is None or expected_revisions.get(entry.entry_key) in (
                    None,
                    entry.revision,
                )
                if not revision_ok:
                    conflicts += 1
                    diagnostics.append(
                        Diagnostic(
                            "REVISION_CONFLICT",
                            "The collection entry changed after this post-process run started.",
                            category=ErrorCategory.CONFLICT,
                            details=(("entry_key", entry.entry_key.to_dict()),),
                        )
                    )
                    continue
                candidates.append(
                    PostProcessCandidate(
                        run_id,
                        entry.entry_key,
                        entry.revision,
                        entry.original,
                        entry.translation,
                        entry.translation or entry.original,
                        entry.stage,
                        context=entry.context,
                        terminology_plugin_id=entry.terminology_plugin_id,
                    )
                )
            elif decision.diagnostic is not None:
                diagnostics.append(decision.diagnostic)

        if checkpoint is not None and resume_after_phase is not None:
            current = self._resumed_candidates(checkpoint, entries)
        else:
            current = tuple(candidates)

        outcomes: list[PostProcessStageOutcome] = []
        checkpoint_complete = True

        def persist(
            result: PostProcessRunResult | None,
            completed: list[PostProcessStageOutcome],
            checkpoint_candidates: tuple[PostProcessCandidate, ...],
        ) -> PostProcessRunResult | None:
            try:
                self._persist(run_id, owner_id, input_fingerprint, completed, checkpoint_candidates)
            except Exception as exc:
                logger.exception("Cannot save post-processing checkpoint for %s", run_id)
                diagnostic = Diagnostic(
                    "POSTPROCESS_CHECKPOINT_SAVE_FAILED",
                    f"无法保存后处理断点：{diagnostic_exception_text(exc) or type(exc).__name__}",
                    category=ErrorCategory.INTERNAL,
                    retryable=True,
                    details=(("error_type", type(exc).__name__),),
                )
                prior = result.report_snapshot.diagnostics if result is not None else tuple(diagnostics)
                cancelled = result is not None and result.operation_result.outcome is OperationOutcome.CANCELLED
                return self._result(
                    OperationOutcome.CANCELLED if cancelled else OperationOutcome.FAILED,
                    run_id,
                    entries,
                    current,
                    outcomes,
                    (*prior, diagnostic),
                    conflicts=conflicts,
                    stage_failed=True,
                    run_spec_summary=run_spec_summary,
                )
            return result

        resume_index = self._resume_index(resume_after_phase)
        for index, stage in enumerate(self._stages):
            if resume_index is not None and index <= resume_index:
                outcomes.append(PostProcessStageOutcome(self._stage_names[index], current))
                continue
            if is_cancelled():
                result = self._result(
                    OperationOutcome.CANCELLED,
                    run_id,
                    entries,
                    current,
                    outcomes,
                    (
                        *diagnostics,
                        Diagnostic(
                            "POSTPROCESS_CANCELLED",
                            "Post-processing was cancelled.",
                            category=ErrorCategory.CANCELLED,
                        ),
                    ),
                    conflicts=conflicts,
                    run_spec_summary=run_spec_summary,
                )
                if checkpoint_complete:
                    return persist(result, outcomes, current) or result
                return result
            started = time.perf_counter()
            before_stage = current
            try:
                stage_outcome = stage(current)
            except Exception as exc:
                phase = self._stage_names[index]
                logger.exception("Post-processing stage %s failed", phase)
                diagnostic = Diagnostic(
                    "POSTPROCESS_STAGE_FAILED",
                    f"后处理阶段 {phase} 失败：{diagnostic_exception_text(exc) or type(exc).__name__}",
                    category=ErrorCategory.INTERNAL,
                    details=(("phase", phase), ("error_type", type(exc).__name__)),
                )
                result = self._result(
                    OperationOutcome.FAILED,
                    run_id,
                    entries,
                    current,
                    outcomes,
                    (*diagnostics, diagnostic),
                    conflicts=conflicts,
                    run_spec_summary=run_spec_summary,
                )
                if checkpoint_complete:
                    return persist(result, outcomes, before_stage) or result
                return result
            duration_ms = int((time.perf_counter() - started) * 1000)
            if stage_outcome.candidates and any(item.run_id != run_id for item in stage_outcome.candidates):
                raise ValueError("post-process stage returned a candidate for another run")
            outcome = replace(stage_outcome, duration_ms=duration_ms)
            outcomes.append(outcome)
            diagnostics.extend(outcome.diagnostics)
            current = outcome.candidates
            stage_cancelled = is_cancelled() or any(
                item.category is ErrorCategory.CANCELLED for item in outcome.diagnostics
            )
            incomplete = any(not candidate.accepted for candidate in current) and any(
                diagnostic.retryable for diagnostic in outcome.diagnostics
            )
            if outcome.failed or stage_cancelled:
                result = self._result(
                    OperationOutcome.CANCELLED if stage_cancelled else OperationOutcome.PARTIAL,
                    run_id,
                    entries,
                    current,
                    outcomes,
                    tuple(diagnostics),
                    conflicts=conflicts,
                    stage_failed=True,
                    run_spec_summary=run_spec_summary,
                )
                if checkpoint_complete:
                    return persist(result, outcomes[:-1], before_stage) or result
                return result
            if incomplete:
                # Keep valid per-entry results flowing through later stages, but
                # never persist a completed prefix beyond a retryable gap.
                if checkpoint_complete:
                    failure = persist(None, outcomes[:-1], before_stage)
                    if failure is not None:
                        return failure
                checkpoint_complete = False
            elif checkpoint_complete:
                failure = persist(None, outcomes, current)
                if failure is not None:
                    return failure

        result = self._result(
            OperationOutcome.PARTIAL if conflicts else OperationOutcome.COMPLETED,
            run_id,
            entries,
            current,
            outcomes,
            tuple(diagnostics),
            conflicts=conflicts,
            run_spec_summary=run_spec_summary,
        )
        if checkpoint_complete:
            return persist(result, outcomes, current) or result
        return result

    def _resume_index(self, resume_after_phase: str | None) -> int | None:
        if resume_after_phase is None:
            return None
        if resume_after_phase not in self._stage_names:
            raise ValueError("post-process resume phase does not match the workload stages")
        return self._stage_names.index(resume_after_phase)

    def _resume_checkpoint(
        self,
        run_id: str,
        owner_id: str,
        input_fingerprint: str,
        resume_after_phase: str | None,
    ) -> PostProcessCheckpoint | None:
        if self._checkpoint_port is None or resume_after_phase is None:
            return None
        checkpoint = self._checkpoint_port.load(run_id)
        if checkpoint is None:
            return None
        checkpoint.validate(owner_id=owner_id, input_fingerprint=input_fingerprint)
        resume_index = self._resume_index(resume_after_phase)
        expected = self._stage_names[: resume_index + 1]
        if checkpoint.completed_phases[: len(expected)] != expected:
            raise ValueError("post-process resume phase does not match the checkpoint")
        return checkpoint

    def _resumed_candidates(
        self, checkpoint: PostProcessCheckpoint, entries: tuple[TranslationInput, ...]
    ) -> tuple[PostProcessCandidate, ...]:
        from .postprocess_checkpoint import restore_candidates_from_checkpoint

        # Old checkpoints omitted scope. Their already-validated input fingerprint
        # binds this reconstruction to the exact original input and EntryKey.
        scopes = {entry.entry_key: entry.terminology_plugin_id for entry in entries}
        return tuple(
            replace(candidate, terminology_plugin_id=scopes.get(candidate.entry_key))
            if candidate.terminology_plugin_id is None
            else candidate
            for candidate in restore_candidates_from_checkpoint(checkpoint)
        )

    def _persist(
        self,
        run_id: str,
        owner_id: str,
        input_fingerprint: str,
        outcomes: list[PostProcessStageOutcome],
        candidates: tuple[PostProcessCandidate, ...],
    ) -> None:
        if self._checkpoint_port is None:
            return
        completed = tuple(outcome.phase for outcome in outcomes)
        entries = tuple(
            checkpoint_entry_from_candidate(
                candidate,
                phase=completed[-1] if completed else "scoped",
                accepted=candidate.accepted,
            )
            for candidate in candidates
        )
        existing = self._checkpoint_port.load(run_id)
        checkpoint = PostProcessCheckpoint(
            run_id=run_id,
            owner_id=owner_id,
            input_fingerprint=input_fingerprint,
            revision=0 if existing is None else existing.revision + 1,
            completed_phases=completed,
            entries=entries,
            schema_version=2 if self._settings_fingerprint is not None else 1,
            settings_fingerprint=self._settings_fingerprint,
        )
        self._checkpoint_port.save(checkpoint)

    @staticmethod
    def _result(
        outcome: OperationOutcome,
        run_id: str,
        entries: tuple[TranslationInput, ...],
        candidates: tuple[PostProcessCandidate, ...],
        stages: list[PostProcessStageOutcome],
        diagnostics: tuple[Diagnostic, ...],
        *,
        conflicts: int = 0,
        stage_failed: bool = False,
        run_spec_summary: Mapping[str, Any] | None = None,
    ) -> PostProcessRunResult:
        accepted = sum(1 for candidate in candidates if candidate.accepted)
        failed_count = conflicts + (1 if stage_failed else 0)
        if outcome is OperationOutcome.PARTIAL and (accepted < 1 or failed_count < 1):
            # The operation contract forbids partial with no success or no failure.
            outcome = OperationOutcome.FAILED if failed_count >= 1 else OperationOutcome.CANCELLED

        issue_count = sum(
            1
            for diagnostic in diagnostics
            if diagnostic.severity in (DiagnosticSeverity.WARNING, DiagnosticSeverity.INFO)
            or diagnostic.category is ErrorCategory.CONFLICT
        )
        skipped = len(entries) - len(candidates)
        snapshot = ReportSnapshot(
            "transbridge.postprocess-report.v1",
            run_id,
            outcome,
            len(entries),
            accepted,
            candidates,
            tuple(stages),
            diagnostics,
            issue_count=issue_count,
            failure_count=failed_count,
            timing_ms=tuple((stage.phase, stage.duration_ms) for stage in stages),
            run_spec_summary=dict(run_spec_summary or {}),
        )
        if outcome is OperationOutcome.CANCELLED:
            verdict = OperationCounts(cancelled=max(1, len(candidates)), skipped=skipped)
            operation_result = OperationResult(
                outcome,
                None,
                diagnostics=snapshot.diagnostics,
                counts=verdict,
                run_id=run_id,
            )
            return PostProcessRunResult(operation_result, snapshot)
        if outcome is OperationOutcome.FAILED:
            verdict = OperationCounts(failed=max(1, failed_count), skipped=skipped)
            operation_result = OperationResult(
                outcome,
                None,
                diagnostics=snapshot.diagnostics,
                counts=verdict,
                run_id=run_id,
            )
            return PostProcessRunResult(operation_result, snapshot)
        verdict = OperationCounts(
            succeeded=accepted,
            failed=failed_count,
            skipped=skipped,
        )
        operation_result = OperationResult(
            outcome,
            snapshot,
            diagnostics=snapshot.diagnostics,
            counts=verdict,
            run_id=run_id,
        )
        return PostProcessRunResult(operation_result, snapshot)
