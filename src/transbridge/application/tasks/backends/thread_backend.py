# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import threading
import time

from .contract import WorkItem


class ThreadBackend:
    """One native thread per job, with bounded shutdown waiting."""

    def __init__(self, *, daemon: bool = False) -> None:
        self._daemon = daemon
        self._lock = threading.RLock()
        self._threads: dict[str, threading.Thread] = {}
        self._closed = False

    def start(self, run_id: str, target: WorkItem) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("thread backend admission is closed")
            if run_id in self._threads:
                raise ValueError(f"run_id is already scheduled: {run_id}")
            thread = threading.Thread(target=target, name=f"transbridge-{run_id}", daemon=self._daemon)
            self._threads[run_id] = thread
            thread.start()

    def cancel_hint(self, run_id: str) -> None:
        del run_id  # native threads only support cooperative cancellation tokens

    def join(self, run_id: str, timeout: float | None = None) -> bool:
        with self._lock:
            thread = self._threads.get(run_id)
        if thread is None:
            return True
        if thread is threading.current_thread():
            return False
        thread.join(timeout)
        return not thread.is_alive()

    def close(self, timeout: float | None = None) -> bool:
        with self._lock:
            self._closed = True
            run_ids = tuple(self._threads)
        deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)
        released = True
        for run_id in run_ids:
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            released = self.join(run_id, remaining) and released
        return released
