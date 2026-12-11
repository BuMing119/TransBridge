# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from transbridge.application.contracts import Diagnostic, OperationOutcome
from transbridge.application.fomod import ArtifactRef, FomodStageId, StageContext, StageResult, StagingPackPublisher

from .cancellation import raise_if_cancelled


class PublishStage:
    stage_id = FomodStageId.PUBLISH
    required_artifacts = ("build_directory",)

    def __init__(self, publisher: StagingPackPublisher | None = None) -> None:
        self._publisher = publisher or StagingPackPublisher()

    def execute(self, context: StageContext) -> StageResult:
        raise_if_cancelled(context.cancellation)
        build = context.require("build_directory")
        result = self._publisher.publish(
            context.spec,
            build.location,
            cancellation=context.cancellation,
            commit_guard=lambda run_id, mutation: context.commit_guard.commit(run_id, mutation),
        )
        if result.outcome in {OperationOutcome.COMPLETED, OperationOutcome.PARTIAL}:
            artifacts = [
                ArtifactRef(
                    "published_archive",
                    "published-archive",
                    result.target,
                    result.artifact_sha256,
                    attributes=(
                        ("run_id", context.spec.run_id),
                        ("target_locale", context.spec.target_locale),
                    ),
                )
            ]
            if result.manifest_path is not None:
                artifacts.append(
                    ArtifactRef(
                        "publish_manifest",
                        "publish-manifest",
                        result.manifest_path,
                    )
                )
            diagnostics = tuple(Diagnostic(d.code, d.message, severity=d.severity) for d in result.diagnostics)
            if result.outcome is OperationOutcome.PARTIAL:
                return StageResult(
                    self.stage_id,
                    OperationOutcome.PARTIAL,
                    artifacts=tuple(artifacts),
                    diagnostics=diagnostics,
                    metrics=(("bytes", int(result.artifact_size or 0)),),
                )
            return StageResult.completed(
                self.stage_id,
                artifacts=tuple(artifacts),
                metrics=(("bytes", int(result.artifact_size or 0)),),
            )
        if result.outcome is OperationOutcome.CANCELLED:
            return StageResult.cancelled(self.stage_id, result.message)
        diagnostics = tuple(Diagnostic(d.code, d.message, severity=d.severity) for d in result.diagnostics) or (
            Diagnostic(result.code, result.message),
        )
        return StageResult(self.stage_id, OperationOutcome.FAILED, diagnostics=diagnostics)
