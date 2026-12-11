# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import threading
from typing import Protocol

from transbridge.application.contracts import JobRef

from ..activity import TaskOwnerScope
from ..history import TASKS_MANAGE_PERMISSION
from ..models import OwnerRef
from ..recovery import TaskRecoveryAvailability
from .contracts import TaskCenterActionError


class TaskRecoveryIntent(Protocol):
    def __call__(self, candidate: TaskRecoveryAvailability, actor: OwnerRef) -> JobRef: ...


class TaskRecoveryIntentRegistry:
    """Feature-owned checkpoint recovery handlers keyed by authoritative job type."""

    def __init__(self) -> None:
        self._handlers: dict[str, TaskRecoveryIntent] = {}
        self._lock = threading.RLock()
        self._request_preflight = None

    def set_request_preflight(self, callback) -> None:
        """Composition-root check before a feature resumes any old checkpoint."""
        self._request_preflight = callback

    def register(self, job_type: str, handler: TaskRecoveryIntent) -> None:
        if not job_type.strip():
            raise ValueError("recovery job_type must not be empty")
        with self._lock:
            existing = self._handlers.get(job_type)
            if existing is not None and existing is not handler:
                raise ValueError(f"recovery intent for {job_type!r} is already registered")
            self._handlers[job_type] = handler

    def supports(self, job_type: str) -> bool:
        with self._lock:
            return job_type in self._handlers

    def recover(self, candidate: TaskRecoveryAvailability, actor: OwnerRef) -> JobRef:
        if not candidate.recoverable:
            raise TaskCenterActionError(
                candidate.reason_code or "checkpoint_not_recoverable",
                candidate.reason_message or "此检查点当前不可恢复。",
            )
        if candidate.owner is None or (
            TASKS_MANAGE_PERMISSION not in actor.permissions and candidate.owner != TaskOwnerScope.from_owner(actor)
        ):
            raise TaskCenterActionError("owner_mismatch", "当前任务所有者不能访问此检查点。")
        if self._request_preflight is not None:
            self._request_preflight(candidate.run_id, candidate.owner, actor)
        with self._lock:
            handler = self._handlers.get(candidate.job_type)
        if handler is None:
            raise TaskCenterActionError("recovery_intent_unregistered", "此任务没有已注册的恢复处理器。")
        ref = handler(candidate, actor)
        if candidate.owner is not None and ref.owner_id != candidate.owner.owner_id:
            raise TaskCenterActionError("recovery_owner_mismatch", "恢复任务必须留在原任务所有者范围内。")
        return ref
