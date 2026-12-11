# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from transbridge.application.tasks import CancellationToken

from ..workloads import AnyTerminologyWorkloadRequest, TerminologyWorkloadResult, TerminologyWorkloadType
from .heartbeat import ProgressHeartbeat
from .run_lease import TerminologyRunLease


@dataclass(frozen=True, slots=True)
class TerminologyExecutionContext:
    cancellation: CancellationToken
    lease: TerminologyRunLease
    progress: ProgressHeartbeat

    def checkpoint(self) -> None:
        self.cancellation.raise_if_cancelled()
        self.lease.raise_if_inactive()

    def can_refill(self) -> bool:
        return self.lease.can_refill()

    def heartbeat(self) -> bool:
        self.checkpoint()
        return self.progress.pulse()


@dataclass(frozen=True, slots=True)
class TerminologyWorkloadExecution:
    """Staged result; ``mutation`` is the only business publication point."""

    result: TerminologyWorkloadResult
    mutation: Callable[[], None]


class TerminologyWorkloadRunner(Protocol):
    def __call__(
        self,
        request: AnyTerminologyWorkloadRequest,
        context: TerminologyExecutionContext,
    ) -> TerminologyWorkloadExecution: ...


class TerminologyWorkloadUnavailableError(LookupError):
    """Raised before submission when composition did not bind a workload."""

    code = "TERMINOLOGY_WORKLOAD_UNAVAILABLE"

    def __init__(self, workload_type: TerminologyWorkloadType) -> None:
        self.workload_type = workload_type
        super().__init__(f"{self.code}: no runner is bound for {workload_type.value}")
