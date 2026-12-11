# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from pathlib import Path

from transbridge.application.contracts import (
    Diagnostic,
    DiagnosticSeverity,
    ErrorCategory,
    OperationCounts,
    OperationOutcome,
    OperationResult,
)

from ..postprocess_snapshot import ReportSnapshot
from .artifacts import report_stem
from .contract import ReportRendererPort, ReportRenderOutcome, ReportRenderResult
from .csv_renderer import CsvReportRenderer
from .excel_renderer import ExcelReportRenderer
from .json_renderer import JsonReportRenderer


def default_report_renderers() -> tuple[ReportRendererPort, ...]:
    return (JsonReportRenderer(), CsvReportRenderer())


def render_report_bundle(
    snapshot: ReportSnapshot,
    *,
    base_dir: Path | None = None,
    max_files_per_format: int = 20,
) -> OperationResult[ReportRenderOutcome]:
    """Render the canonical JSON/CSV/Excel bundle and rotate durable history."""
    if max_files_per_format < 1:
        raise ValueError("max_files_per_format must be at least one")
    result = render_report(
        snapshot,
        (JsonReportRenderer(), CsvReportRenderer(), ExcelReportRenderer()),
        base_dir=base_dir,
    )
    rotation_diagnostics: list[Diagnostic] = []
    if base_dir is not None and result.value is not None:
        stem = report_stem(snapshot)
        for suffix in ("json", "csv", "xlsx"):
            try:
                _rotate_artifacts(base_dir, stem, suffix, keep=max_files_per_format)
            except OSError as exc:
                rotation_diagnostics.append(
                    Diagnostic(
                        "REPORT_ROTATION_FAILED",
                        "A report history rotation failed; newly rendered artifacts are unaffected.",
                        category=ErrorCategory.INTERNAL,
                        severity=DiagnosticSeverity.WARNING,
                        details=(("format", suffix), ("error_type", type(exc).__name__)),
                    )
                )
    if rotation_diagnostics and result.value is not None:
        return OperationResult(
            result.outcome,
            result.value,
            diagnostics=(*result.diagnostics, *rotation_diagnostics),
            counts=result.counts,
            artifact_refs=result.artifact_refs,
            run_id=result.run_id,
        )
    return result


def render_report(
    snapshot: ReportSnapshot,
    renderers: tuple[ReportRendererPort, ...] | None = None,
    *,
    base_dir: Path | None = None,
) -> OperationResult[ReportRenderOutcome]:
    """Render all projections; never roll back committed business.

    A renderer exception is recorded as a REPORT_RENDER_FAILED diagnostic and
    a failed count. The render operation becomes PARTIAL or FAILED, while the
    already-committed translation operation remains unaffected.
    """
    renderers = renderers or default_report_renderers()
    artifacts: list[ReportRenderResult] = []
    diagnostics: list[Diagnostic] = []
    failed = 0
    for renderer in renderers:
        try:
            artifacts.append(renderer.render(snapshot, base_dir=base_dir))
        except Exception as exc:
            failed += 1
            diagnostics.append(
                Diagnostic(
                    "REPORT_RENDER_FAILED",
                    "A report renderer failed; committed results are unaffected.",
                    category=ErrorCategory.INTERNAL,
                    severity=DiagnosticSeverity.ERROR,
                    details=(
                        ("renderer", renderer.name),
                        ("error_type", type(exc).__name__),
                    ),
                )
            )
    value = ReportRenderOutcome(tuple(artifacts), len(artifacts), failed, snapshot.run_id)
    if failed == 0:
        outcome = OperationOutcome.COMPLETED
        counts = OperationCounts(succeeded=len(artifacts))
        return OperationResult(outcome, value, counts=counts, run_id=snapshot.run_id)
    if artifacts:
        outcome = OperationOutcome.PARTIAL
        counts = OperationCounts(succeeded=len(artifacts), failed=failed)
        return OperationResult(outcome, value, diagnostics=tuple(diagnostics), counts=counts, run_id=snapshot.run_id)
    outcome = OperationOutcome.FAILED
    counts = OperationCounts(failed=failed)
    return OperationResult(outcome, None, diagnostics=tuple(diagnostics), counts=counts, run_id=snapshot.run_id)


def _rotate_artifacts(base_dir: Path, stem: str, suffix: str, *, keep: int) -> None:
    artifacts = sorted(
        base_dir.glob(f"{stem}-*.{suffix}"),
        key=lambda path: (path.stat().st_mtime_ns, path.name),
        reverse=True,
    )
    for obsolete in artifacts[keep:]:
        obsolete.unlink(missing_ok=True)
