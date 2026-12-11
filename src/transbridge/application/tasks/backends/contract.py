# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, runtime_checkable

WorkItem = Callable[[], None]


@runtime_checkable
class TaskBackend(Protocol):
    def start(self, run_id: str, target: WorkItem) -> None: ...

    def cancel_hint(self, run_id: str) -> None: ...

    def join(self, run_id: str, timeout: float | None = None) -> bool: ...

    def close(self, timeout: float | None = None) -> bool: ...
