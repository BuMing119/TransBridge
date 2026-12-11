# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable

from ..workloads import TerminologyExpectedState
from .commit_guard import TerminologyBusinessGuardResult


class UnavailableTerminologyCommitPort:
    """Fail-closed composition default until persistence wires a real guard."""

    def commit_if_current(
        self,
        expected: TerminologyExpectedState,
        mutation: Callable[[], None],
    ) -> TerminologyBusinessGuardResult:
        del expected, mutation
        return TerminologyBusinessGuardResult(False, "TERMINOLOGY_COMMIT_PORT_UNAVAILABLE")
