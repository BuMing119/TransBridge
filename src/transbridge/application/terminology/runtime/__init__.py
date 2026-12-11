# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""TaskRuntime integration for long-running terminology workloads.

The module owns orchestration only.  Builders, publishers, and renderers are
injected by composition so their repositories remain the authority for the
business-level expected-state comparison and mutation.
"""

from .commit_guard import (
    TerminologyBusinessGuardResult,
    TerminologyCommitGuard,
    TerminologyCommitOutcome,
    TerminologyCommitPort,
)
from .execution import (
    TerminologyExecutionContext,
    TerminologyWorkloadExecution,
    TerminologyWorkloadRunner,
    TerminologyWorkloadUnavailableError,
)
from .heartbeat import DEFAULT_TERMINOLOGY_HEARTBEAT_SECONDS, ProgressHeartbeat
from .run_lease import TerminologyRunLease
from .task_entrypoint import TerminologyTaskEntrypoint
from .unavailable_commit import UnavailableTerminologyCommitPort
from .workload_registry import TerminologyWorkloadRegistry

__all__ = [
    "DEFAULT_TERMINOLOGY_HEARTBEAT_SECONDS",
    "ProgressHeartbeat",
    "TerminologyBusinessGuardResult",
    "TerminologyCommitGuard",
    "TerminologyCommitOutcome",
    "TerminologyCommitPort",
    "TerminologyExecutionContext",
    "TerminologyRunLease",
    "TerminologyTaskEntrypoint",
    "TerminologyWorkloadExecution",
    "TerminologyWorkloadRegistry",
    "TerminologyWorkloadRunner",
    "TerminologyWorkloadUnavailableError",
    "UnavailableTerminologyCommitPort",
]
