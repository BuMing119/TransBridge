# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from transbridge.application.terminology.build_drafts import decisions_from_build
from transbridge.application.terminology.renderers.quality_excel import QualityExcelRenderer
from transbridge.application.terminology.report_queries import TerminologyReportQueryService
from transbridge.application.terminology.reports import NoDraftIdentity, TerminologyReportSnapshotFactory
from transbridge.application.terminology.runtime import TerminologyExecutionContext, TerminologyWorkloadExecution
from transbridge.application.terminology.workloads import (
    ReportRenderWorkloadRequest,
    TerminologyPhase,
    TerminologyProgress,
    TerminologyWorkloadResult,
    TerminologyWorkloadType,
)

from ..terminology_storage import empty_digest


class ReportRunner:
    def __init__(self, repositories, state) -> None:
        self._repositories = repositories
        self._state = state

    def __call__(self, request, runtime: TerminologyExecutionContext) -> TerminologyWorkloadExecution:
        if not isinstance(request, ReportRenderWorkloadRequest):
            raise TypeError("report runner received another workload")
        payload = self._state.get(self._state.report_payloads, request.report_snapshot_digest)
        repository = self._repositories.for_project(request.project_id)
        build = repository.get_build(payload["build_ref"])
        draft = repository.active_draft(request.project_id, request.variant_id)
        effective = repository.effective_version(request.project_id, request.variant_id)
        factory = TerminologyReportSnapshotFactory(repository)
        if draft is None:
            report = factory.freeze(
                build.ref,
                no_draft=NoDraftIdentity(
                    request.project_id,
                    request.variant_id,
                    None if effective is None else effective.ref.version_id,
                    empty_digest() if effective is None else effective.ref.content_digest,
                ),
                terms=decisions_from_build(build),
            )
        else:
            report = factory.freeze(build.ref, draft=draft)
        runtime.progress.update(TerminologyProgress(TerminologyPhase.RENDER, 1, 2))

        def mutation() -> None:
            ref = repository.put_report_snapshot(report)
            QualityExcelRenderer(TerminologyReportQueryService(repository)).render(ref, payload["target"])
            self._state.put(self._state.latest_reports, (request.project_id, request.variant_id), ref)

        return TerminologyWorkloadExecution(
            TerminologyWorkloadResult(TerminologyWorkloadType.REPORT_RENDER, output_ref=str(payload["target"])),
            mutation,
        )
