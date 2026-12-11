# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bounded immutable terminal-task history and recording lifecycle."""

from .filesystem import FilesystemTaskHistoryPort
from .in_memory import InMemoryTaskHistoryPort
from .record import TASK_HISTORY_SCHEMA_VERSION, TASKS_MANAGE_PERMISSION, TaskHistoryError, TaskHistoryRecord
from .recorder import TaskEventSource, TaskHistoryFailure, TaskHistoryRecorder
from .storage import TaskHistoryPort

__all__ = [
    "TASKS_MANAGE_PERMISSION",
    "TASK_HISTORY_SCHEMA_VERSION",
    "TaskHistoryError",
    "TaskHistoryRecord",
    "TaskHistoryPort",
    "InMemoryTaskHistoryPort",
    "FilesystemTaskHistoryPort",
    "TaskEventSource",
    "TaskHistoryFailure",
    "TaskHistoryRecorder",
]
