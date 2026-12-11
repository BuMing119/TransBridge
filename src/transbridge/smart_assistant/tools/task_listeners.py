# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Task event subscriptions captured with the task lock and delivered after release."""

from collections.abc import Callable
from functools import partial
import logging
from typing import Literal

logger = logging.getLogger(__name__)
Event = Literal["updated", "finished", "terminal"]


class TaskListeners:
    def __init__(self) -> None:
        self._subscriptions: dict[Event, list[tuple[Callable, Callable]]] = {
            "updated": [],
            "finished": [],
            "terminal": [],
        }

    def add(self, event: Event, callback: Callable) -> None:
        self._subscriptions[event].append((callback, callback))

    def add_legacy(self, callback: Callable, *, success: bool) -> None:
        def deliver(task_id, succeeded, message, data):
            if succeeded == success:
                callback(task_id, (data or {}) if succeeded else message)

        self._subscriptions["finished"].append((callback, deliver))

    def remove(self, callback: Callable) -> None:
        for event, subscriptions in self._subscriptions.items():
            self._subscriptions[event] = [(owner, fn) for owner, fn in subscriptions if owner != callback]

    def snapshot(self, event: Event) -> tuple[Callable, ...]:
        return tuple(fn for _, fn in self._subscriptions[event])

    def clear(self) -> None:
        for subscriptions in self._subscriptions.values():
            subscriptions.clear()


def dispatch_callbacks(dispatch, callbacks, *args):
    for callback in callbacks:
        dispatch(partial(_deliver, callback, *args))


def _deliver(callback, *args):
    try:
        callback(*args)
    except Exception as exc:
        logger.warning("TaskManager 回调异常: %s", exc)
