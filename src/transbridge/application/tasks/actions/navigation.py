# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import threading
from typing import Protocol

from ..activity import TaskNavigationIntent
from ..desktop_scope import is_retired_entrypoint
from ..history import TaskHistoryRecord
from ..models import OwnerRef
from .contracts import TaskCenterAction


class TaskHistoryNavigator(Protocol):
    def resolve(
        self,
        record: TaskHistoryRecord,
        actor: OwnerRef,
        action: TaskCenterAction,
    ) -> TaskNavigationIntent | None: ...


class TaskHistoryNavigationRegistry:
    """Resolves opaque artifacts to shell intents without interpreting paths."""

    def __init__(self) -> None:
        self._handlers: dict[str, TaskHistoryNavigator] = {}
        self._lock = threading.RLock()

    def register(self, job_type: str, navigator: TaskHistoryNavigator) -> None:
        if not job_type.strip():
            raise ValueError("navigation job_type must not be empty")
        with self._lock:
            existing = self._handlers.get(job_type)
            if existing is not None and existing is not navigator:
                raise ValueError(f"task navigator for {job_type!r} is already registered")
            self._handlers[job_type] = navigator

    def resolve(
        self,
        record: TaskHistoryRecord,
        actor: OwnerRef,
        action: TaskCenterAction,
    ) -> TaskNavigationIntent | None:
        if action not in {TaskCenterAction.OPEN_RESULT, TaskCenterAction.OPEN_LOG}:
            raise ValueError("navigation registry only accepts open actions")
        if not record.visible_to(actor):
            return None
        with self._lock:
            navigator = self._handlers.get(record.job_type)
        return None if navigator is None else navigator.resolve(record, actor, action)

    def prepare_retry(self, record: TaskHistoryRecord, actor: OwnerRef) -> TaskNavigationIntent | None:
        """Open feature-owned preparation; this never submits or replays a task."""
        if not record.visible_to(actor) or is_retired_entrypoint(record.owner.entrypoint):
            return None
        with self._lock:
            navigator = self._handlers.get(record.job_type)
        prepare = getattr(navigator, "prepare_retry", None)
        return None if prepare is None else prepare(record, actor)

    def unregister(self, job_type: str, navigator: TaskHistoryNavigator) -> None:
        with self._lock:
            if self._handlers.get(job_type) is navigator:
                self._handlers.pop(job_type)
