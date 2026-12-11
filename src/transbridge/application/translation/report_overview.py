# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Quality counts shared by desktop and assistant reports."""

from dataclasses import dataclass

from .postprocess_snapshot import ReportSnapshot


@dataclass(frozen=True, slots=True)
class TranslationReportOverview:
    errors: int
    warnings: int
    changed: int
    needs_review: int


def report_overview(snapshot: ReportSnapshot | None) -> TranslationReportOverview:
    if snapshot is None:
        return TranslationReportOverview(0, 0, 0, 0)
    errors = sum(1 for item in snapshot.diagnostics if item.severity.value == "error")
    warnings = sum(1 for item in snapshot.diagnostics if item.severity.value == "warning")
    changed = sum(1 for item in snapshot.candidates if item.text != item.before_text)
    needs_review = sum(
        1
        for item in snapshot.candidates
        if not item.accepted or dict(item.report_details).get("review_status") == "needs_review"
    )
    return TranslationReportOverview(errors, warnings, changed, needs_review)
