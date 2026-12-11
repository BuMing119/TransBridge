# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Immutable post-process candidates, stage outcomes and canonical report snapshots."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
import math
from typing import Any, Protocol

from transbridge.application.contracts import (
    Diagnostic,
    ErrorCategory,
    OperationOutcome,
    OperationResult,
)
from transbridge.application.io import EntryKey, EntryRevision
from transbridge.application.security import project_business_data

from .workload_models import canonical_hash


def _normalize_report_value(value: object) -> Any:
    """Detach JSON report data while honoring explicit secret/diagnostic values.

    Entry identities, model explanations and quoted source text are business
    values. Their spelling does not determine whether they are credentials.
    """
    value = project_business_data(value)
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        return {str(key): _normalize_report_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_normalize_report_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_normalize_report_value(item) for item in value), key=str)
    return str(value)


def _normalize_report_mapping(value: Mapping[object, object]) -> dict[str, Any]:
    normalized = _normalize_report_value(value)
    if not isinstance(normalized, dict):  # pragma: no cover - guarded by Mapping input
        raise TypeError("report value must normalize to an object")
    return normalized


def _normalize_diagnostic(diagnostic: Diagnostic) -> Diagnostic:
    details = _normalize_report_mapping(dict(diagnostic.details))
    return Diagnostic(
        code=diagnostic.code,
        message=str(_normalize_report_value(diagnostic.message)),
        severity=diagnostic.severity,
        category=diagnostic.category,
        retryable=diagnostic.retryable,
        details=tuple(sorted(details.items())),
    )


@dataclass(frozen=True, slots=True)
class PostProcessCandidate:
    """One immutable value as it moves through the post-processing stages."""

    run_id: str
    entry_key: EntryKey
    before_revision: EntryRevision
    original: str
    before_text: str
    text: str
    stage: int
    phases: tuple[str, ...] = ()
    accepted: bool = True
    context: str = ""
    report_details: tuple[tuple[str, Any], ...] = ()
    terminology_plugin_id: str | None = None

    def __post_init__(self) -> None:
        """Detach report evidence and migrate the old embedded terminology scope."""
        details = dict(self.report_details)
        legacy_plugin_id = details.pop("terminology_plugin_id", None)
        if self.terminology_plugin_id is None and isinstance(legacy_plugin_id, str) and legacy_plugin_id.strip():
            object.__setattr__(self, "terminology_plugin_id", legacy_plugin_id)
        if self.terminology_plugin_id is not None and (
            not isinstance(self.terminology_plugin_id, str) or not self.terminology_plugin_id.strip()
        ):
            raise ValueError("terminology plugin ID must be absent or non-empty")
        normalized = _normalize_report_mapping(details)
        object.__setattr__(self, "report_details", tuple(sorted(normalized.items())))

    def with_text(self, text: str, phase: str) -> PostProcessCandidate:
        if not text:
            raise ValueError("post-process candidates must not have an empty text")
        return replace(self, text=text, phases=(*self.phases, phase))

    def with_accepted(self, accepted: bool) -> PostProcessCandidate:
        return replace(self, accepted=accepted)

    def with_report_details(self, details: Mapping[str, Any]) -> PostProcessCandidate:
        return replace(self, report_details=tuple(details.items()))

    def to_dict(self) -> dict[str, Any]:
        value = {
            "entry_key": self.entry_key.to_dict(),
            "before_revision": self.before_revision.value,
            "original": self.original,
            "before": self.before_text,
            "candidate": self.text,
            "stage": self.stage,
            "phases": list(self.phases),
            "accepted": self.accepted,
            "context": self.context,
            "report_details": _normalize_report_mapping(dict(self.report_details)),
        }
        if self.terminology_plugin_id is not None:
            value["terminology_plugin_id"] = self.terminology_plugin_id
        return value


@dataclass(frozen=True, slots=True)
class PostProcessStageOutcome:
    phase: str
    candidates: tuple[PostProcessCandidate, ...]
    diagnostics: tuple[Diagnostic, ...] = ()
    duration_ms: int = 0

    @property
    def failed(self) -> bool:
        return any(
            diagnostic.category in {ErrorCategory.INTERNAL, ErrorCategory.EXTERNAL} for diagnostic in self.diagnostics
        )


class PostProcessStagePort(Protocol):
    phase: str

    def __call__(self, candidates: tuple[PostProcessCandidate, ...]) -> PostProcessStageOutcome: ...


@dataclass(frozen=True, slots=True)
class ReportSnapshot:
    """The only report source for UI, Excel, and durable history."""

    schema: str
    run_id: str
    outcome: OperationOutcome
    input_count: int
    accepted_count: int
    candidates: tuple[PostProcessCandidate, ...]
    stage_outcomes: tuple[PostProcessStageOutcome, ...]
    diagnostics: tuple[Diagnostic, ...]
    issue_count: int = 0
    failure_count: int = 0
    timing_ms: tuple[tuple[str, int], ...] = ()
    run_spec_summary: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Detach report evidence without changing business text or identities."""
        normalized_diagnostics = tuple(_normalize_diagnostic(item) for item in self.diagnostics)
        normalized_stages = tuple(
            replace(
                outcome,
                diagnostics=tuple(_normalize_diagnostic(item) for item in outcome.diagnostics),
            )
            for outcome in self.stage_outcomes
        )
        object.__setattr__(self, "diagnostics", normalized_diagnostics)
        object.__setattr__(self, "stage_outcomes", normalized_stages)
        object.__setattr__(self, "run_spec_summary", _normalize_report_mapping(self.run_spec_summary))

    @property
    def fingerprint(self) -> str:
        return canonical_hash(self.to_dict())

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "run_id": self.run_id,
            "outcome": self.outcome.value,
            "counts": {"input": self.input_count, "accepted": self.accepted_count},
            "entries": [candidate.to_dict() for candidate in self.candidates],
            "stages": [
                {
                    "phase": outcome.phase,
                    "duration_ms": outcome.duration_ms,
                    "entries": [candidate.to_dict() for candidate in outcome.candidates],
                    "diagnostics": [
                        _normalize_report_mapping(diagnostic.to_dict()) for diagnostic in outcome.diagnostics
                    ],
                }
                for outcome in self.stage_outcomes
            ],
            "diagnostics": [_normalize_report_mapping(diagnostic.to_dict()) for diagnostic in self.diagnostics],
            "issues": self.issue_count,
            "failures": self.failure_count,
            "timing_ms": list(self.timing_ms),
            "run_spec_summary": _normalize_report_mapping(self.run_spec_summary),
        }


@dataclass(frozen=True, slots=True)
class PostProcessRunResult:
    """Operation contract plus an always-available terminal report snapshot."""

    operation_result: OperationResult[ReportSnapshot]
    report_snapshot: ReportSnapshot
