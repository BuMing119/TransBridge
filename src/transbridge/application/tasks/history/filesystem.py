# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import threading

from ..models import OwnerRef
from .record import TASK_HISTORY_SCHEMA_VERSION, TaskHistoryError, TaskHistoryRecord
from .storage import append_immutable, validate_limit, validate_optional_limit


class FilesystemTaskHistoryPort:
    """Small bounded JSON adapter using atomic replacement.

    The constructor receives its data root from composition; this module never
    chooses a user directory on its own.
    """

    def __init__(self, root: str | Path, *, max_records: int = 500) -> None:
        validate_limit(max_records)
        self._root = Path(root)
        self._path = self._root / "task-history-v1.json"
        self._max_records = max_records
        self._lock = threading.RLock()

    def append(self, record: TaskHistoryRecord) -> None:
        with self._lock:
            records = list(self._read())
            changed = append_immutable(records, record, max_records=self._max_records)
            if changed:
                self._write(tuple(records))

    def list(self, actor: OwnerRef, *, limit: int | None = None) -> tuple[TaskHistoryRecord, ...]:
        validate_optional_limit(limit)
        with self._lock:
            records = tuple(record for record in reversed(self._read()) if record.visible_to(actor))
        return records if limit is None else records[:limit]

    def _read(self) -> tuple[TaskHistoryRecord, ...]:
        if not self._path.exists():
            return ()
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise TaskHistoryError("history_corrupt", str(exc)) from exc
        if not isinstance(payload, dict) or payload.get("schema_version") != TASK_HISTORY_SCHEMA_VERSION:
            raise TaskHistoryError("history_schema_unsupported", "history root schema is unsupported")
        values = payload.get("records")
        if not isinstance(values, list):
            raise TaskHistoryError("history_corrupt", "history records must be an array")
        return tuple(TaskHistoryRecord.from_dict(value) for value in values)

    def _write(self, records: tuple[TaskHistoryRecord, ...]) -> None:
        self._root.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {
                "schema_version": TASK_HISTORY_SCHEMA_VERSION,
                "records": [record.to_dict() for record in records],
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        descriptor = -1
        temporary: Path | None = None
        try:
            descriptor, raw_path = tempfile.mkstemp(prefix=".task-history.", suffix=".tmp", dir=self._root)
            temporary = Path(raw_path)
            with os.fdopen(descriptor, "wb") as stream:
                descriptor = -1
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._path)
            temporary = None
        except OSError as exc:
            raise TaskHistoryError("history_write_failed", str(exc)) from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if temporary is not None:
                temporary.unlink(missing_ok=True)
