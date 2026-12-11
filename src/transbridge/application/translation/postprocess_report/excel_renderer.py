# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import io
import json
from pathlib import Path

from ..postprocess_snapshot import ReportSnapshot
from ..review_report import add_review_sheet, review_label, style_report_workbook
from .artifacts import report_artifact
from .contract import ReportRenderResult
from .spreadsheet import spreadsheet_value


class ExcelReportRenderer:
    """Additive renderer; keeps the canonical snapshot as the only source."""

    name = "excel"

    def render(self, snapshot: ReportSnapshot, *, base_dir: Path | None = None) -> ReportRenderResult:
        try:
            from openpyxl import Workbook  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - degraded environment probe
            raise RuntimeError("openpyxl is unavailable; Excel rendering is degraded") from exc

        workbook = Workbook()
        summary = workbook.active
        summary.title = "Summary"
        summary.append(("schema", _excel_value(snapshot.schema)))
        summary.append(("run_id", _excel_value(snapshot.run_id)))
        summary.append(("outcome", _excel_value(snapshot.outcome.value)))
        summary.append(("input_count", snapshot.input_count))
        summary.append(("accepted_count", snapshot.accepted_count))
        summary.append(("issue_count", snapshot.issue_count))
        summary.append(("failure_count", snapshot.failure_count))
        for key, value in sorted(snapshot.run_spec_summary.items()):
            summary.append((f"run_spec.{key}", _excel_value(value)))

        entries = workbook.create_sheet("Entries")
        entries.append((
            "namespace",
            "local_key",
            "original",
            "before",
            "candidate",
            "stage",
            "accepted",
            "phases",
            "context",
            "result_status",
            "confidence",
            "needs_arbitration",
            "verdict",
            "refined_translation",
            "changes",
            "note",
            "issues",
            "review_status",
            "review_label",
            "review_reason",
            "detected_issues",
            "review_before_text",
        ))
        for candidate in snapshot.candidates:
            key = candidate.entry_key.to_dict()
            details = dict(candidate.report_details)
            entries.append(
                tuple(
                    _excel_value(value)
                    for value in (
                        key.get("namespace", ""),
                        key.get("local_key", ""),
                        candidate.original,
                        candidate.before_text,
                        candidate.text,
                        candidate.stage,
                        candidate.accepted,
                        ", ".join(candidate.phases),
                        candidate.context,
                        details.get("result_status", ""),
                        details.get("confidence", ""),
                        details.get("needs_arbitration", ""),
                        details.get("verdict", ""),
                        details.get("refined_translation", ""),
                        details.get("changes", ()),
                        details.get("note", ""),
                        details.get("issues", ()),
                        details.get("review_status", ""),
                        review_label(details),
                        details.get("review_reason", ""),
                        details.get("detected_issues", ()),
                        details.get("review_before_text", candidate.before_text),
                    )
                )
            )

        diagnostics = workbook.create_sheet("Diagnostics")
        diagnostics.append(("entry_id", "code", "severity", "category", "message", "retryable"))
        for diagnostic in snapshot.diagnostics:
            details = dict(diagnostic.details)
            entry_key = details.get("entry_key")
            entry_id = entry_key.get("local_key", "") if isinstance(entry_key, dict) else ""
            diagnostics.append(
                tuple(
                    _excel_value(value)
                    for value in (
                        entry_id,
                        diagnostic.code,
                        diagnostic.severity.value,
                        diagnostic.category.value if diagnostic.category else "",
                        diagnostic.message,
                        diagnostic.retryable,
                    )
                )
            )

        stages = workbook.create_sheet("Stages")
        stages.append(("phase", "duration_ms", "entry_count", "diagnostic_count"))
        for outcome in snapshot.stage_outcomes:
            stages.append(
                tuple(
                    _excel_value(value)
                    for value in (
                        outcome.phase,
                        outcome.duration_ms,
                        len(outcome.candidates),
                        len(outcome.diagnostics),
                    )
                )
            )

        add_review_sheet(workbook, snapshot, _excel_value)
        style_report_workbook(workbook)
        stream = io.BytesIO()
        workbook.save(stream)
        content = stream.getvalue()
        return report_artifact(snapshot, content, renderer=self.name, suffix="xlsx", base_dir=base_dir)


def _excel_value(value: object) -> object:
    if isinstance(value, str):
        return spreadsheet_value(value)
    if value is None or isinstance(value, (int, float, bool)):
        return value
    serialized = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return spreadsheet_value(serialized)
