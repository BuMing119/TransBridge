# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from transbridge.application.tasks import TaskCancelled, TaskRuntime

from ..workloads import TerminologyExpectedState
from .run_lease import TerminologyRunLease


@dataclass(frozen=True, slots=True)
class TerminologyBusinessGuardResult:
    """Result of an atomic repository-side compare-and-mutate operation."""

    current: bool
    diagnostic: str | None = None

    def __post_init__(self) -> None:
        if not self.current and (self.diagnostic is None or not self.diagnostic.strip()):
            raise ValueError("a rejected terminology business guard requires a diagnostic code")


class TerminologyCommitPort(Protocol):
    """Atomically compare every expected-state field and invoke ``mutation``.

    Implementations must compare Project and Variant revisions, source graph
    and source fingerprints, effective/base versions, draft identity/revision,
    and build freshness.  ``mutation`` must not be invoked when any comparison
    fails.
    """

    def commit_if_current(
        self,
        expected: TerminologyExpectedState,
        mutation: Callable[[], None],
    ) -> TerminologyBusinessGuardResult: ...


@dataclass(frozen=True, slots=True)
class TerminologyCommitOutcome:
    runtime_accepted: bool
    business_current: bool
    committed: bool
    diagnostic: str | None = None


class TerminologyCommitGuard:
    """Combine the TaskRuntime permit and repository expected-state guard."""

    def __init__(
        self,
        runtime: TaskRuntime,
        lease: TerminologyRunLease,
        commit_port: TerminologyCommitPort,
    ) -> None:
        self._runtime = runtime
        self._lease = lease
        self._commit_port = commit_port

    def commit(
        self,
        expected: TerminologyExpectedState,
        mutation: Callable[[], None],
    ) -> TerminologyCommitOutcome:
        self._lease.raise_if_inactive()
        permit = self._runtime.commit_permit(self._lease.ref, self._lease.owner)
        business_result: TerminologyBusinessGuardResult | None = None

        def guarded_mutation() -> None:
            nonlocal business_result
            business_result = self._commit_port.commit_if_current(expected, mutation)

        accepted = self._runtime.try_commit(permit, guarded_mutation)
        if not accepted.accepted:
            if accepted.reason == "cancelled":
                raise TaskCancelled("cancelled before terminology commit")
            raise RuntimeError(f"terminology runtime commit rejected: {accepted.reason}")
        if business_result is None:
            raise RuntimeError("terminology commit port returned no guard result")
        return TerminologyCommitOutcome(
            runtime_accepted=True,
            business_current=business_result.current,
            committed=business_result.current,
            diagnostic=business_result.diagnostic,
        )
