# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import threading

from ..workloads import TerminologyWorkloadType
from .execution import TerminologyWorkloadRunner, TerminologyWorkloadUnavailableError


class TerminologyWorkloadRegistry:
    """Central catalog for all four workload types and their injected runners."""

    def __init__(self) -> None:
        self._runners: dict[TerminologyWorkloadType, TerminologyWorkloadRunner] = {}
        self._lock = threading.RLock()

    @property
    def workload_types(self) -> tuple[TerminologyWorkloadType, ...]:
        with self._lock:
            return tuple(workload_type for workload_type in TerminologyWorkloadType if workload_type in self._runners)

    def bind(self, workload_type: TerminologyWorkloadType, runner: TerminologyWorkloadRunner) -> None:
        with self._lock:
            self._runners[workload_type] = runner

    def runner_for(self, workload_type: TerminologyWorkloadType) -> TerminologyWorkloadRunner:
        with self._lock:
            try:
                return self._runners[workload_type]
            except KeyError as exc:
                raise TerminologyWorkloadUnavailableError(workload_type) from exc
