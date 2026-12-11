# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Result of executing a single task source."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from transbridge.application.translation.task_scope import SourceTask

if TYPE_CHECKING:
    from .result_presenter import PolishApplySummary


@dataclass
class SourceOutcome:
    task: SourceTask
    translation: object | None = None
    polish: dict = field(default_factory=dict)
    polish_summary: PolishApplySummary | None = None
    error: str = ""
    failed_keys: tuple[str, ...] = ()
    snapshot: object | None = None
    report: object | None = None
    log_dir: str = ""
    diagnostics: tuple = ()
    cancelled: bool = False
    record_snapshot: object | None = None

    @property
    def successful(self) -> bool:
        return not self.error and not self.failed_keys
