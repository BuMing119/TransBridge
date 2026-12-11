# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import threading

from ..models import OwnerRef
from .record import TaskHistoryRecord
from .storage import append_immutable, validate_limit, validate_optional_limit


class InMemoryTaskHistoryPort:
    def __init__(self, *, max_records: int = 500) -> None:
        validate_limit(max_records)
        self._max_records = max_records
        self._records: list[TaskHistoryRecord] = []
        self._lock = threading.RLock()

    def append(self, record: TaskHistoryRecord) -> None:
        with self._lock:
            append_immutable(self._records, record, max_records=self._max_records)

    def list(self, actor: OwnerRef, *, limit: int | None = None) -> tuple[TaskHistoryRecord, ...]:
        validate_optional_limit(limit)
        with self._lock:
            records = tuple(record for record in reversed(self._records) if record.visible_to(actor))
        return records if limit is None else records[:limit]
