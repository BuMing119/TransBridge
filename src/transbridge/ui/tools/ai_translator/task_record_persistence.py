# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reuse unchanged report payloads while publishing small task status updates."""

from datetime import UTC, datetime
import logging
from pathlib import Path

from transbridge.application.translation.task_history import TaskHistoryStore


class TaskRecordPersistence:
    """Owned by one serialized record writer; accessed only by its worker."""

    def __init__(self):
        self._record = None
        self._rows = {}
        self._sources = ()
        self._cancelled = False
        self._payload = None

    def save(
        self,
        directory,
        sources,
        ledger,
        request,
        *,
        created_at,
        state,
        history=None,
        result_run_id=None,
        owner=None,
        **status,
    ):
        from .source_execution import build_task_record
        from .task_record_inputs import ledger_outcomes

        directory = None if directory is None else Path(directory)
        cancelled = state == "cancelled"
        reusable = (
            self._record is not None
            and self._payload is not None
            and (history is not None or self._payload.parent.parent == directory)
            and self._sources == sources
            and self._cancelled == cancelled
            and len(self._rows) == len(ledger.entries)
            and all(self._rows.get(key) is row for key, row in ledger.entries.items())
        )
        if reusable:
            ended_at = self._record.get("ended_at") if self._record["state"] == state else None
            if state in {"completed", "cancelled", "failed", "error"} and ended_at is None:
                ended_at = datetime.now(UTC).isoformat()
            fields = {"state": state, "ended_at": ended_at, **status}
            record = {**self._record, **fields}
            changed = any(self._record.get(key) != value for key, value in fields.items())
            if changed:
                record["updated_at"] = datetime.now(UTC).isoformat()
        else:
            outcomes = ledger_outcomes(sources, ledger, cancelled=cancelled)
            record = build_task_record(outcomes, request, state=state, applied=status["applied"], saved=status["saved"])
            record.update(created_at=created_at, **status)
            if history is not None and result_run_id is not None:
                record["recovery_task_id"] = result_run_id
        try:
            if directory is None and history is None:
                raise RuntimeError("项目目录不可用")
            store = history or TaskHistoryStore(directory)
            if reusable:
                # This compares only small metadata, and rejects a different
                # payload generation instead of applying a stale writer's state.
                reference = self._payload if history is not None else self._payload.name
                revision = store.update_metadata(request.run_id, expected_record_file=reference, **fields)
                if history is not None:
                    self._payload = revision
            else:
                if history is None:
                    self._payload = store.save(record)
                else:
                    from transbridge.application.translation.task_result_recovery import recovery_result_rows

                    self._payload = history.save(
                        record, candidates=recovery_result_rows(ledger), result_run_id=result_run_id, owner=owner
                    )
        except Exception as exc:
            logging.getLogger(__name__).exception("Could not save AI task history %s", request.run_id)
            return record, str(exc)
        self._record = record
        self._rows = ledger.entries
        self._sources = sources
        self._cancelled = cancelled
        return record, ""
