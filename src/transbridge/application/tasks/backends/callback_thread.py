# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .contract import WorkItem


@dataclass(slots=True)
class CallbackThreadBackend:
    """QThread/signal-friendly wrapper without importing or inheriting Qt types."""

    dispatch: Callable[[str, WorkItem], None]
    cancel: Callable[[str], None] = lambda _run_id: None
    wait: Callable[[str, float | None], bool] = lambda _run_id, _timeout: True
    release: Callable[[float | None], bool] = lambda _timeout: True

    def start(self, run_id: str, target: WorkItem) -> None:
        self.dispatch(run_id, target)

    def cancel_hint(self, run_id: str) -> None:
        self.cancel(run_id)

    def join(self, run_id: str, timeout: float | None = None) -> bool:
        return self.wait(run_id, timeout)

    def close(self, timeout: float | None = None) -> bool:
        return self.release(timeout)
