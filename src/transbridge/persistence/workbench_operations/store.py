# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Serialize local review decisions and script retries across connections and windows."""

from collections.abc import Callable
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

from transbridge.application.io.mutation import EntrySnapshot
from transbridge.application.workbench_api.operations import OperationRecord
from transbridge.application.workbench_api.proposals import Proposal
from transbridge.config.storage_location import location_directory
from transbridge.persistence.project_store.entry_codec import encode_json
from transbridge.sdk.protocol import WorkbenchError

from .codec import decision_values, decode_record, encode_proposals
from .connection import transaction


def _replay(
    db: sqlite3.Connection, grant_id: str, operation_id: str, request: str | None = None
) -> OperationRecord | None:
    row = db.execute(
        """SELECT o.*, r.request FROM request r JOIN operation o
        ON o.grant_id = r.grant_id AND o.operation_id = r.target
        WHERE r.grant_id = ? AND r.operation_id = ?""",
        (grant_id, operation_id),
    ).fetchone()
    if row is None:
        return None
    if request is not None and row["request"] != request:
        raise WorkbenchError("OPERATION_CONFLICT", "操作 ID 已用于其他请求，请核对原操作。")
    return decode_record(row)


def _current(db: sqlite3.Connection, record: OperationRecord) -> OperationRecord:
    current = _replay(db, record.grant_id, record.operation_id)
    if current != record:
        raise WorkbenchError("OPERATION_CONFLICT", "审核记录已变化，请刷新后重新核对。")
    return current


def _revoked(db: sqlite3.Connection, grant_id: str) -> bool:
    return db.execute("SELECT 1 FROM revoked WHERE grant_id=?", (grant_id,)).fetchone() is not None


def _save_decision(db: sqlite3.Connection, result: OperationRecord) -> OperationRecord:
    cursor = db.execute(
        """UPDATE operation SET revision=?, status=?, approved=?, confirmed=?, conflicts=?
        WHERE project_operation_id=? AND revision=?""",
        (*decision_values(result), result.project_operation_id, result.revision - 1),
    )
    if cursor.rowcount != 1:
        raise WorkbenchError("OPERATION_CONFLICT", "审核记录已变化，请刷新后重新核对。")
    return result


def _insert(db: sqlite3.Connection, record: OperationRecord, canonical: str) -> None:
    try:
        db.execute(
            "INSERT INTO operation VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                record.grant_id,
                record.operation_id,
                record.project_id,
                record.variant_id,
                record.source,
                record.project_operation_id,
                record.created_at,
                record.undo_of,
                encode_proposals(record.proposals),
                *decision_values(record),
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise WorkbenchError("OPERATION_CONFLICT", "操作已登记，请核对历史记录。") from exc
    db.execute(
        "INSERT INTO request VALUES (?,?,?,?)", (record.grant_id, record.operation_id, canonical, record.operation_id)
    )


class OperationStore:
    """Short transactions only. Never hold a connection during review or a project command."""

    def __init__(self, path: Path | None = None):
        self.path = path or location_directory() / "workbench" / "operations.sqlite3"

    def get(self, grant_id: str, operation_id: str) -> OperationRecord | None:
        with transaction(self.path) as db:
            return None if db is None else _replay(db, grant_id, operation_id)

    def replay(self, grant_id: str, operation_id: str, request: dict) -> OperationRecord | None:
        with transaction(self.path) as db:
            return None if db is None else _replay(db, grant_id, operation_id, encode_json(request))

    def register(
        self,
        *,
        grant_id: str,
        operation_id: str,
        project_id: str,
        variant_id: str,
        source: str,
        request: dict,
        proposals: tuple[Proposal, ...],
        undo_of: str = "",
        conflicts: tuple[str, ...] = (),
        check: Callable[[], None] | None = None,
    ) -> tuple[OperationRecord, bool]:
        with transaction(self.path, write=True, check=check) as db:
            canonical = encode_json(request)
            existing = _replay(db, grant_id, operation_id, canonical)
            if existing is not None:
                if (existing.project_id, existing.variant_id, existing.source, existing.undo_of) != (
                    project_id,
                    variant_id,
                    source,
                    undo_of,
                ):
                    raise WorkbenchError("OPERATION_CONFLICT", "已有请求不属于当前操作范围。")
                return existing, False
            if _revoked(db, grant_id):
                raise WorkbenchError("BINDING_EXPIRED", "本次授权已撤销。")
            if len({p.ref for p in proposals}) != len(proposals) or len({p.key for p in proposals}) != len(proposals):
                raise WorkbenchError("DUPLICATE_TARGET", "同一词条只能登记一次。")
            if undo_of:
                original = db.execute(
                    """SELECT 1 FROM operation WHERE project_operation_id=? AND project_id=? AND variant_id=?
                    AND source=? AND undo_of='' AND status IN ('staged','saved','save_failed','superseded')""",
                    (undo_of, project_id, variant_id, source),
                ).fetchone()
                if original is None:
                    raise WorkbenchError("OPERATION_CONFLICT", "请在原工程核对已提交的修改。")
            record = OperationRecord(
                grant_id=grant_id,
                operation_id=operation_id,
                project_id=project_id,
                variant_id=variant_id,
                source=source,
                project_operation_id=uuid4().hex,
                status="awaiting_review" if proposals else "unchanged",
                proposals=tuple(proposals),
                created_at=time.time(),
                undo_of=undo_of,
                conflicts=tuple(conflicts),
            )
            _insert(db, record, canonical)
            return record, True

    def approve(
        self, record: OperationRecord, approved: tuple[Proposal, ...], *, conflicts: tuple[str, ...] | None = None
    ) -> OperationRecord:
        with transaction(self.path, write=True) as db:
            return _save_decision(db, _current(db, record).approve(approved, conflicts))

    def update(
        self,
        record: OperationRecord,
        status: str,
        *,
        after: tuple[EntrySnapshot, ...] | None = None,
        conflicts: tuple[str, ...] | None = None,
    ) -> OperationRecord:
        with transaction(self.path, write=True) as db:
            if status == "awaiting_review" and _revoked(db, record.grant_id):
                status = "cancelled"
            result = _current(db, record).advance(status, after=after, conflicts=conflicts)
            return _save_decision(db, result)

    def cancel(
        self,
        grant_id: str,
        operation_id: str,
        target_id: str,
        request: dict,
        *,
        check: Callable[[], None] | None = None,
    ) -> OperationRecord:
        with transaction(self.path, write=True, check=check) as db:
            canonical = encode_json(request)
            existing = _replay(db, grant_id, operation_id, canonical)
            if existing is not None:
                return existing
            record = _replay(db, grant_id, target_id)
            if record is None or record.operation_id != target_id:
                raise WorkbenchError("OPERATION_NOT_FOUND", "本次授权下找不到目标操作。")
            if record.status != "awaiting_review" or operation_id == target_id:
                raise WorkbenchError("OPERATION_CONFLICT", "请核对待审建议及取消操作 ID。")
            result = _save_decision(db, record.advance("cancelled", after=None, conflicts=None))
            db.execute("INSERT INTO request VALUES (?,?,?,?)", (grant_id, operation_id, canonical, target_id))
            return result

    def revoke(self, grant_id: str) -> None:
        if not self.path.exists():
            return
        with transaction(self.path, write=True) as db:
            db.execute("INSERT OR IGNORE INTO revoked VALUES (?)", (grant_id,))
            db.execute(
                """UPDATE operation SET status='cancelled', revision=revision+1
                WHERE grant_id=? AND status='awaiting_review'""",
                (grant_id,),
            )

    def history(self, project_id: str, variant_id: str, source: str) -> tuple[OperationRecord, ...]:
        with transaction(self.path) as db:
            if db is None:
                return ()
            rows = db.execute(
                """SELECT * FROM operation WHERE project_id=? AND variant_id=? AND source=? AND status!='unchanged'
                ORDER BY created_at DESC, rowid DESC""",
                (project_id, variant_id, source),
            )
            return tuple(map(decode_record, rows))
