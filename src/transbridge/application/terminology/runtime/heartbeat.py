# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
import threading
import time

from transbridge.application.tasks import TaskRuntime

from ..workloads import TerminologyProgress
from .run_lease import TerminologyRunLease

DEFAULT_TERMINOLOGY_HEARTBEAT_SECONDS = 1.5


class ProgressHeartbeat:
    """Emit stable progress and cooperative heartbeats without another thread."""

    def __init__(
        self,
        runtime: TaskRuntime,
        lease: TerminologyRunLease,
        *,
        monotonic_clock: Callable[[], float] = time.monotonic,
        interval_seconds: float = 2.0,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("heartbeat interval must be positive")
        self._runtime = runtime
        self._lease = lease
        self._clock = monotonic_clock
        self._interval = interval_seconds
        self._lock = threading.Lock()
        self._latest: TerminologyProgress | None = None
        self._latest_signature: tuple[object, ...] | None = None
        self._last_emitted_at: float | None = None
        self._heartbeat_sequence = 0

    @property
    def latest(self) -> TerminologyProgress | None:
        with self._lock:
            return self._latest

    def update(self, progress: TerminologyProgress, *, force: bool = False) -> None:
        signature = (progress.phase, progress.current_object, *progress.count_signature)
        with self._lock:
            changed = signature != self._latest_signature
            self._latest = progress
            if not (force or changed):
                return
            self._emit_locked(progress)

    def pulse(self) -> bool:
        """Emit the unchanged snapshot once two seconds have elapsed."""

        with self._lock:
            if self._latest is None:
                return False
            now = self._clock()
            if self._last_emitted_at is not None and now - self._last_emitted_at < self._interval:
                return False
            self._heartbeat_sequence += 1
            self._emit_locked(self._latest, emitted_at=now)
            return True

    def _emit_locked(self, progress: TerminologyProgress, *, emitted_at: float | None = None) -> None:
        self._lease.raise_if_inactive()
        self._runtime.update_progress(
            self._lease.ref,
            self._lease.owner,
            progress.to_payload(heartbeat_sequence=self._heartbeat_sequence),
        )
        self._latest_signature = (progress.phase, progress.current_object, *progress.count_signature)
        self._last_emitted_at = self._clock() if emitted_at is None else emitted_at
