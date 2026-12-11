# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from transbridge.application.terminology.runtime import TerminologyExecutionContext, TerminologyWorkloadExecution
from transbridge.application.terminology.workloads import (
    HistoryCompareWorkloadRequest,
    TerminologyPhase,
    TerminologyProgress,
    TerminologyWorkloadResult,
    TerminologyWorkloadType,
)


class HistoryCompareRunner:
    def __init__(self, repositories, state) -> None:
        self._repositories = repositories
        self._state = state

    def __call__(self, request, runtime: TerminologyExecutionContext) -> TerminologyWorkloadExecution:
        if not isinstance(request, HistoryCompareWorkloadRequest):
            raise TypeError("history compare runner received another workload")
        from transbridge.application.terminology.diff import CanonicalDiffEngine

        payload = self._state.get(self._state.compare_payloads, request.compare_digest)
        repository = self._repositories.for_project(request.project_id)
        historical_ref = payload["historical"]
        current_ref = payload["current"]
        runtime.progress.update(TerminologyProgress(TerminologyPhase.VALIDATE, 1, 2))
        comparison = repository.direct_canonical_diff(historical_ref, current_ref)
        if comparison is None:
            historical = repository.get_version(historical_ref)
            current = repository.get_version(current_ref)
            comparison = CanonicalDiffEngine().compare(
                historical,
                target_version_id=current.ref.version_id,
                decisions=current.decisions,
                conflicts=current.conflicts,
                manual_actions=current.manual_actions,
            )
        runtime.checkpoint()

        def mutation() -> None:
            self._state.put(
                self._state.latest_comparisons,
                (request.project_id, request.variant_id),
                comparison,
            )

        runtime.progress.update(TerminologyProgress(TerminologyPhase.FINALIZE, 2, 2))
        return TerminologyWorkloadExecution(
            TerminologyWorkloadResult(TerminologyWorkloadType.HISTORY_COMPARE, output_ref=comparison.content_digest),
            mutation,
        )
