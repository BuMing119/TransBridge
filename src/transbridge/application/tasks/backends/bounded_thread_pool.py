# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeout
import threading
import time

from .contract import WorkItem


class BoundedThreadPoolBackend:
    """Thread pool capped at three concurrent workloads by contract."""

    def __init__(self, *, max_workers: int = 3, thread_name_prefix: str = "transbridge-task") -> None:
        if not 1 <= max_workers <= 3:
            raise ValueError("max_workers must be between 1 and 3")
        self.max_workers = max_workers
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix=thread_name_prefix)
        self._lock = threading.RLock()
        self._futures: dict[str, Future[None]] = {}
        self._closed = False

    def start(self, run_id: str, target: WorkItem) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("thread-pool backend admission is closed")
            if run_id in self._futures:
                raise ValueError(f"run_id is already scheduled: {run_id}")
            self._futures[run_id] = self._executor.submit(target)

    def cancel_hint(self, run_id: str) -> None:
        with self._lock:
            future = self._futures.get(run_id)
        if future is not None:
            future.cancel()

    def join(self, run_id: str, timeout: float | None = None) -> bool:
        with self._lock:
            future = self._futures.get(run_id)
        if future is None:
            return True
        try:
            future.result(timeout=timeout)
        except FutureTimeout:
            return False
        except BaseException:  # workload wrapper owns state and diagnostics
            return True
        return True

    def close(self, timeout: float | None = None) -> bool:
        with self._lock:
            self._closed = True
            run_ids = tuple(self._futures)
        deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)
        released = True
        for run_id in run_ids:
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            released = self.join(run_id, remaining) and released
        self._executor.shutdown(wait=released, cancel_futures=False)
        return released
