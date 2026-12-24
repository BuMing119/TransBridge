# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Apply a per-service cap inside the application's shared fair admission queue."""

from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from threading import Lock
from time import monotonic

from transbridge.application.translation.ai_request_budget import AiRequestBudget, EventState


class ServiceCapacity:
    """Keep live charges across a service configuration reload, even if its limit changes."""

    def __init__(self):
        self._active = 0
        self._lock = Lock()

    def available(self, limit):
        with self._lock:
            return self._active < limit

    def try_enter(self, limit):
        with self._lock:
            if self._active >= limit:
                return False
            self._active += 1
            return True

    def leave(self):
        with self._lock:
            self._active -= 1


@dataclass(frozen=True)
class _Ready:
    capacity: ServiceCapacity
    limit: int
    running: EventState | None

    def is_set(self):
        return (self.running is None or self.running.is_set()) and self.capacity.available(self.limit)


@dataclass(frozen=True)
class ServiceBudget:
    """Never wait for service capacity while holding a global outbound slot."""

    total: AiRequestBudget
    capacity: ServiceCapacity
    limit: int
    require_current: Callable[[], None]

    def snapshot(self):
        return self.total.snapshot()

    def notify_state_changed(self):
        self.total.notify_state_changed()

    def acquire(self, *, pause_event=None, timeout=None, is_cancelled=None, **options):
        def cancelled():
            self.require_current()
            return is_cancelled is not None and is_cancelled()

        ready = _Ready(self.capacity, self.limit, pause_event)
        deadline = None if timeout is None else monotonic() + timeout
        while True:
            with ExitStack() as lease:
                lease.enter_context(
                    self.total.acquire(pause_event=ready, timeout=timeout, is_cancelled=cancelled, **options)
                )
                # Another lane may have won the last service slot between
                # queue admission and this nonblocking check. Requeue on loss.
                if self.capacity.try_enter(self.limit):
                    lease.callback(self.capacity.leave)
                    return lease.pop_all()
            if deadline is not None:
                timeout = max(0, deadline - monotonic())
                if not timeout:
                    raise TimeoutError("等待模型服务并发额度超时")
