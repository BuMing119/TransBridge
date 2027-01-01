# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from transbridge.application.contracts import JobRef

from ..activity import TaskActionAvailability, TaskNavigationIntent


class TaskCenterAction(StrEnum):
    RECOVER = "recover"
    RETRY = "retry"
    OPEN_RESULT = "open_result"
    OPEN_LOG = "open_log"


class TaskCenterActionError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class TaskCenterItem:
    """Safe UI projection; the underlying record remains behind the use case."""

    source: str
    key: str
    run_id: str | None
    display_name: str
    state_label: str
    revision: int | None
    available_actions: TaskActionAvailability
    reason_message: str = ""
    retry_requires_preparation: bool = False
    retry_failed_files: bool = False


@dataclass(frozen=True, slots=True)
class TaskCenterActionResult:
    job_ref: JobRef | None = None
    navigation: TaskNavigationIntent | None = None
