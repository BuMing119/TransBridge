# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read-only, project-independent evidence for later FOMOD updates."""

from dataclasses import dataclass

from .review import ReviewReport, ReviewRow


@dataclass(frozen=True, slots=True)
class FomodSummary:
    run_id: str
    archive_name: str
    created_at: str
    game: str
    source_locale: str
    target_locale: str
    status: str
    reusable_count: int


@dataclass(frozen=True, slots=True)
class FomodHistory:
    summary: FomodSummary
    report: ReviewReport
    output_archive: str
    diagnostics: tuple[str, ...]

    @property
    def baseline(self) -> tuple[ReviewRow, ...]:
        # An approved text without a cross-version identity is useful for review only.
        return tuple(row for row in self.report.rows if row.reusable and row.identity)
