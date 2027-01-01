# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from pathlib import Path

from transbridge.application.contracts import (
    Diagnostic,
    DomainError,
    ErrorCategory,
    OperationCounts,
    OperationOutcome,
    OperationResult,
)
from transbridge.application.workbench_statistics import StatisticsSummary

from ..export_log import record_publication
from ..publish import PublishResult
from .plan import HydratedWriteDraft


def export_scope(draft: HydratedWriteDraft, projection_metadata: dict[str, str], entries) -> dict[str, object]:
    """Keep provenance and coverage tied to the exact projection used by this export."""
    stats = StatisticsSummary.from_entries(entries)
    return {
        "source_id": dict(draft.context.metadata).get("source_id", ""),
        "project_id": draft.context.project_id or "",
        "variant_id": draft.context.variant_id or "",
        "variant_revision": draft.variant_revision,
        "scheme_id": projection_metadata.get("terminology_profile_id", ""),
        "scheme_revision": str(projection_metadata.get("terminology_profile_revision", "")),
        "untranslated": stats.untranslated,
        "review": stats.needs_review,
    }


def operation_result(result: PublishResult, run_id: str) -> OperationResult[dict[str, object]]:
    record_publication(result)
    if result.outcome in {OperationOutcome.COMPLETED, OperationOutcome.PARTIAL}:
        value = {
            "outcomes": (
                {
                    "object_ref": result.target_path,
                    "label": Path(result.target_path).name,
                    "status": "succeeded" if result.outcome is OperationOutcome.COMPLETED else "unknown",
                    "code": result.code,
                    "retryable": False,
                },
            ),
            "manifest": None if result.manifest is None else result.manifest.target_path,
            "backup_path": result.backup_path,
        }
        artifacts = (result.target_path,) if result.published else ()
        if result.outcome is OperationOutcome.COMPLETED:
            return OperationResult.completed(
                value,
                counts=OperationCounts(succeeded=1),
                artifact_refs=artifacts,
                run_id=run_id,
            )
        return OperationResult.partial(
            value,
            counts=OperationCounts(succeeded=1, failed=1),
            diagnostics=(Diagnostic(result.code, result.message),),
            artifact_refs=artifacts,
            run_id=run_id,
        )
    if result.outcome is OperationOutcome.CANCELLED:
        return OperationResult.cancelled(Diagnostic(result.code, result.message), run_id=run_id)
    if result.code == "PUBLISH_RESULT_UNKNOWN":
        return OperationResult.failed(
            DomainError(
                ErrorCategory.EXTERNAL,
                result.code,
                result.message,
                details={"target_path": result.target_path, "backup_path": result.backup_path},
            ),
            run_id=run_id,
        )
    return failed(result.code, result.message, run_id)


def failed(code: str, message: str, run_id: str) -> OperationResult:
    return OperationResult.failed(
        DomainError(ErrorCategory.EXTERNAL, code, message),
        run_id=run_id,
    )
