# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from typing import Protocol

from ..models import OwnerRef
from .record import TaskHistoryError, TaskHistoryRecord


class TaskHistoryPort(Protocol):
    def append(self, record: TaskHistoryRecord) -> None: ...

    def list(self, actor: OwnerRef, *, limit: int | None = None) -> tuple[TaskHistoryRecord, ...]: ...


def append_immutable(
    records: list[TaskHistoryRecord],
    record: TaskHistoryRecord,
    *,
    max_records: int,
) -> bool:
    for existing in records:
        if existing.run_id != record.run_id:
            continue
        if existing == record:
            return False
        raise TaskHistoryError(
            "history_immutable_conflict",
            f"terminal history for run {record.run_id!r} already exists",
        )
    records.append(record)
    if len(records) > max_records:
        del records[: len(records) - max_records]
    return True


def validate_limit(limit: int) -> None:
    if isinstance(limit, bool) or limit <= 0:
        raise ValueError("max_records must be positive")


def validate_optional_limit(limit: int | None) -> None:
    if limit is not None and (isinstance(limit, bool) or limit < 0):
        raise ValueError("limit must not be negative")
