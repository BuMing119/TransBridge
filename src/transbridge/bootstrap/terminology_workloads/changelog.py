# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from transbridge.application.terminology.renderers import ArtifactPublishPolicy
from transbridge.application.terminology.renderers.changelog_excel import ChangeLogExcelRenderer
from transbridge.application.terminology.renderers.changelog_markdown import ChangeLogMarkdownRenderer
from transbridge.application.terminology.runtime import TerminologyExecutionContext, TerminologyWorkloadExecution
from transbridge.application.terminology.workloads import (
    ChangelogRenderWorkloadRequest,
    TerminologyPhase,
    TerminologyProgress,
    TerminologyWorkloadResult,
    TerminologyWorkloadType,
)


class ChangelogRunner:
    def __init__(self, repositories, state) -> None:
        self._repositories = repositories
        self._state = state

    def __call__(self, request, runtime: TerminologyExecutionContext) -> TerminologyWorkloadExecution:
        if not isinstance(request, ChangelogRenderWorkloadRequest):
            raise TypeError("changelog runner received another workload")
        payload = self._state.get(self._state.changelog_payloads, request.changelog_document_digest)
        repository = self._repositories.for_project(request.project_id)
        policy = ArtifactPublishPolicy.OVERWRITE if payload["overwrite"] else ArtifactPublishPolicy.FAIL_IF_EXISTS
        runtime.progress.update(TerminologyProgress(TerminologyPhase.RENDER, 1, 2))

        def mutation() -> None:
            ChangeLogMarkdownRenderer(repository.changelogs).render(payload["ref"], payload["markdown"], policy=policy)
            ChangeLogExcelRenderer(repository.changelogs).render(payload["ref"], payload["excel"], policy=policy)

        return TerminologyWorkloadExecution(
            TerminologyWorkloadResult(TerminologyWorkloadType.CHANGELOG_RENDER, output_ref=str(payload["markdown"])),
            mutation,
        )
