# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import threading
from typing import Protocol

from ..events import JobEvent, JobEventType, Subscription, TaskEventFilter
from .record import TaskHistoryError, TaskHistoryRecord
from .storage import TaskHistoryPort


class TaskEventSource(Protocol):
    def subscribe(
        self,
        callback: Callable[[JobEvent], None],
        *,
        event_filter: TaskEventFilter | None = None,
    ) -> Subscription: ...


@dataclass(frozen=True, slots=True)
class TaskHistoryFailure:
    run_id: str
    code: str
    message: str


class TaskHistoryRecorder:
    """Records terminal events without participating in task state changes."""

    def __init__(
        self,
        events: TaskEventSource,
        history: TaskHistoryPort,
        *,
        on_failure: Callable[[TaskHistoryFailure], None] | None = None,
    ) -> None:
        self._events = events
        self._history = history
        self._on_failure = on_failure
        self._subscription: Subscription | None = None
        self._lock = threading.RLock()

    def start(self) -> None:
        with self._lock:
            if self._subscription is not None:
                return
            self._subscription = self._events.subscribe(
                self._on_event,
                event_filter=TaskEventFilter(event_types=frozenset({JobEventType.FINISHED})),
            )

    def close(self) -> None:
        with self._lock:
            subscription, self._subscription = self._subscription, None
        if subscription is not None:
            subscription.close()

    def _on_event(self, event: JobEvent) -> None:
        try:
            self._history.append(TaskHistoryRecord.from_terminal_event(event))
        except Exception as exc:  # history failure must never rewrite task state
            if self._on_failure is None:
                return
            code = exc.code if isinstance(exc, TaskHistoryError) else "history_write_failed"
            self._on_failure(
                TaskHistoryFailure(
                    run_id=event.snapshot.ref.run_id or event.snapshot.ref.job_id,
                    code=code,
                    message=str(exc),
                )
            )
