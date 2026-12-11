# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from transbridge.application.contracts import JobRef
from transbridge.application.tasks import CancellationToken, JobState, OwnerRef, TaskRuntime


class TerminologyRunLease:
    """Run-bound lease that quarantines late or foreign workload activity."""

    def __init__(
        self,
        runtime: TaskRuntime,
        ref: JobRef,
        owner: OwnerRef,
        *,
        input_fingerprint: str,
        cancellation: CancellationToken,
    ) -> None:
        self._runtime = runtime
        self._ref = ref
        self._owner = owner
        self._input_fingerprint = input_fingerprint
        self._cancellation = cancellation

    @property
    def ref(self) -> JobRef:
        return self._ref

    @property
    def owner(self) -> OwnerRef:
        return self._owner

    def is_active(self) -> bool:
        if self._cancellation.is_cancelled:
            return False
        snapshot = self._runtime.get(self._ref, self._owner)
        return (
            snapshot.ref.run_id == self._ref.run_id
            and snapshot.state is JobState.RUNNING
            and snapshot.specification.input_fingerprint == self._input_fingerprint
        )

    def can_refill(self) -> bool:
        """Whether a fan-out workload may submit another unit of work."""

        return self.is_active()

    def raise_if_inactive(self) -> None:
        if self._cancellation.is_cancelled:
            self._cancellation.raise_if_cancelled()
        if not self.is_active():
            raise RuntimeError("terminology run lease is stale or inactive")
