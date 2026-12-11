# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from ..budgets import TerminologyBudget
from ..feature_gates import GateCheckStatus, TerminologyReleaseEvidence

BUNDLE_SCHEMA_VERSION: Final = 1

FORMAL_MANIFEST_SCHEMA_VERSION: Final = 2

FORMAL_WORKLOAD: Final = "project-terminology-formal-v1"

FORMAL_PROFILE: Final = "formal-gate-v1"

FORMAL_SCALES: Final = ("regular", "stress")

FORMAL_SCENARIOS: Final = (
    "full-cold",
    "full-warm",
    "repeat",
    "changed-10pct",
    "query",
    "history",
    "compare",
    "report",
    "changelog",
    "cancel",
)


@dataclass(frozen=True, slots=True)
class BudgetObservation:
    value: int | float | bool | str | None
    statistic: str
    evidence: str


@dataclass(frozen=True, slots=True)
class BudgetCheckResult:
    budget: TerminologyBudget
    status: GateCheckStatus
    observation: BudgetObservation


@dataclass(frozen=True, slots=True)
class TerminologyBenchmarkBundleResult:
    evidence: TerminologyReleaseEvidence
    budget_checks: tuple[BudgetCheckResult, ...]
    diagnostics: tuple[str, ...]
    shall_passed: bool
    should_passed: bool


@dataclass(frozen=True, slots=True)
class TerminologyBenchmarkBundleArtifact:
    path: Path
    artifact_digest: str
    result: TerminologyBenchmarkBundleResult
