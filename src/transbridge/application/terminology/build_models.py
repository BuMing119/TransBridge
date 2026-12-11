# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Terminology build completeness, freshness, and immutable extraction results."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Self

from .errors import StaleBuildError
from .references import BuildResultRef, nonnegative_revision, required_text
from .term_facts import BilingualEvidence, ConflictGroup, TermCandidate


class BuildCompleteness(StrEnum):
    FULL = "full"
    PARTIAL = "partial"


class BuildFreshness(StrEnum):
    CURRENT = "current"
    STALE = "stale"


class LlmExtractionStatus(StrEnum):
    PERFORMED = "performed"
    SKIPPED = "skipped"
    UNAVAILABLE = "unavailable"
    PARTIAL = "partial"


@dataclass(frozen=True, slots=True)
class BuildSummary:
    source_count: int
    evidence_count: int
    candidate_count: int
    conflict_count: int
    excluded_count: int = 0

    def __post_init__(self) -> None:
        for name in ("source_count", "evidence_count", "candidate_count", "conflict_count", "excluded_count"):
            nonnegative_revision(getattr(self, name), name.replace("_", " "))


@dataclass(frozen=True, slots=True)
class BuildResult:
    ref: BuildResultRef
    project_id: str
    variant_id: str
    summary: BuildSummary
    evidence: tuple[BilingualEvidence, ...] = ()
    candidates: tuple[TermCandidate, ...] = ()
    conflicts: tuple[ConflictGroup, ...] = ()
    excluded_reasons: tuple[tuple[str, int], ...] = ()
    diagnostics: tuple[str, ...] = ()
    completeness: BuildCompleteness = BuildCompleteness.FULL
    freshness: BuildFreshness = BuildFreshness.CURRENT
    llm_status: LlmExtractionStatus = LlmExtractionStatus.SKIPPED
    input_digest: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "project_id", required_text(self.project_id, "project ID"))
        object.__setattr__(self, "variant_id", required_text(self.variant_id, "variant ID"))
        object.__setattr__(self, "evidence", tuple(sorted(self.evidence, key=lambda item: item.evidence_id)))
        object.__setattr__(self, "candidates", tuple(sorted(self.candidates, key=lambda item: item.candidate_id)))
        object.__setattr__(self, "conflicts", tuple(sorted(self.conflicts, key=lambda item: item.conflict_group_id)))
        reasons = tuple(
            sorted(
                (required_text(key, "exclusion reason"), nonnegative_revision(count, "exclusion count"))
                for key, count in self.excluded_reasons
            )
        )
        if len({key for key, _ in reasons}) != len(reasons):
            raise ValueError("exclusion reasons must be unique")
        object.__setattr__(self, "excluded_reasons", reasons)
        object.__setattr__(self, "diagnostics", tuple(self.diagnostics))
        object.__setattr__(self, "completeness", BuildCompleteness(self.completeness))
        object.__setattr__(self, "freshness", BuildFreshness(self.freshness))
        object.__setattr__(self, "llm_status", LlmExtractionStatus(self.llm_status))
        if self.input_digest is not None:
            object.__setattr__(self, "input_digest", required_text(self.input_digest, "build input digest"))

    def require_publishable(self, *, allow_partial: bool = False) -> Self:
        if self.freshness is BuildFreshness.STALE:
            raise StaleBuildError("a stale build cannot be published")
        if self.completeness is BuildCompleteness.PARTIAL and not allow_partial:
            raise ValueError("a partial build requires an explicit publish policy")
        return self
