# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""SQLite release journal. Only reserve, resume or reconcile can claim a target."""

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from pathlib import Path
import re
import sqlite3
from threading import local
import time
from uuid import uuid4

from transbridge.application.nexus.contracts import NexusError
from transbridge.application.nexus.journal import (
    JournalError,
    ReleaseConflict,
    ReleaseEvent,
    ReleaseIntent,
    ReleaseRecord,
    ReleaseStep,
)
from transbridge.application.nexus.privacy import validate_public_text
from transbridge.application.nexus.release_plan import require_confirmation
from transbridge.config.storage_location import location_directory
from transbridge.persistence.v2.filesystem import OsPersistenceFilesystem
from transbridge.persistence.v2.models import ReadOnlyWriteRefused
from transbridge.persistence.v2.session_write_lease import persistence_write_lease

from .release_codec import decode_record, encode_intent, encode_progress
from .release_database import transaction

_EXECUTING = local()


def _validate_run(run_id: str) -> None:
    if not run_id.strip() or "://" in run_id:
        raise NexusError("无法识别这次发布。请先查看发布记录，避免重复提交。")
    validate_public_text(run_id)


def _duplicate(
    db: sqlite3.Connection, intent: ReleaseIntent, *, original: ReleaseRecord | None = None
) -> ReleaseRecord | None:
    # A new-file reservation has no chain ID. A receipt later aliases the
    # proposed name to the real chain, including while a supplement is pending.
    plan = intent.plan()
    row = db.execute(
        """SELECT * FROM releases
        WHERE mod_id=:mod AND release_id!=:original AND (
            (busy AND (:writes_page OR writes_page))
            OR ((target=:target OR ('file:' || actual_file_id)=:target OR
                 (:actual!='' AND (actual_file_id=:actual OR target='file:' || :actual)))
                AND (busy OR (published AND (
                    (archive=:archive AND version=:version)
                    OR rowid > (SELECT rowid FROM releases WHERE release_id=:original)
                ))))
        ) ORDER BY busy DESC, rowid DESC LIMIT 1""",
        {
            "mod": plan.selection.page.mod_id,
            "target": intent.target,
            "writes_page": intent.writes_page,
            "archive": plan.archive.sha256,
            "version": plan.metadata.version,
            "original": original.release_id if original else "",
            "actual": original.file_id if original else "",
        },
    ).fetchone()
    if row is None:
        return None
    if row["account_id"] != plan.account.account_id:
        raise NexusError("其他账号在这个汉化页面有发布记录。请切换到该账号查看结果。")
    return decode_record(row)


def _claim(db: sqlite3.Connection, intent: ReleaseIntent, *, original: ReleaseRecord | None = None) -> None:
    duplicate = _duplicate(db, intent, original=original)
    if duplicate is not None:
        raise ReleaseConflict(duplicate.release_id)


def _read(db: sqlite3.Connection | None, release_id: str, *, busy: bool = False) -> ReleaseRecord:
    row = None if db is None else db.execute("SELECT * FROM releases WHERE release_id=?", (release_id,)).fetchone()
    if row is None:
        raise JournalError("本机找不到这条发布记录，请检查数据文件夹是否已更换。")
    if busy and not row["busy"]:
        raise ReleaseConflict(release_id)
    return decode_record(row)


def _audit(
    db: sqlite3.Connection,
    record: ReleaseRecord,
    step: str,
    state: str,
    detail: str = "",
    operator_id: int | None = None,
) -> None:
    db.execute(
        "INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            record.release_id,
            record.run_id,
            step,
            state,
            record.updated_at,
            detail,
            operator_id,
            record.upload_id,
            record.file_id,
            record.version_id,
            record.game_scoped_id,
        ),
    )


def _save(db: sqlite3.Connection, record: ReleaseRecord, step: str, *, operator_id: int | None = None) -> ReleaseRecord:
    db.execute(
        "UPDATE releases SET progress=?, busy=?, published=?, actual_file_id=? WHERE release_id=?",
        (
            encode_progress(record),
            record.status in {"pending", "unknown"},
            record.state("file") == "done",
            record.file_id,
            record.release_id,
        ),
    )
    entry = next(s for s in record.steps if s.step == step)
    _audit(db, record, step, entry.state, entry.detail, operator_id)
    return record


def _new_run(db: sqlite3.Connection, record: ReleaseRecord, run_id: str) -> ReleaseRecord:
    _validate_run(run_id)
    if db.execute(
        "SELECT 1 FROM events WHERE release_id=? AND run_id=? LIMIT 1", (record.release_id, run_id)
    ).fetchone():
        raise ReleaseConflict(record.release_id)
    return replace(record, run_id=run_id, updated_at=time.time())


class ReleaseStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path if path is not None else location_directory() / "nexus" / "releases.sqlite3"

    @contextmanager
    def execution(self, release_id: str) -> Iterator[None]:
        """Prevent another window resolving an in-flight call as never sent."""
        if not re.fullmatch("[0-9a-f]{32}", release_id):
            raise NexusError("无法打开这条发布记录，请刷新后重新选择。")
        with ExitStack() as stack:
            # The shared OS lease permits same-thread nesting. A second window
            # reached through a callback must not re-enter release recovery.
            if not hasattr(_EXECUTING, "releases"):
                _EXECUTING.releases = set()
            if release_id in _EXECUTING.releases:
                raise ReleaseConflict(release_id)
            _EXECUTING.releases.add(release_id)
            stack.callback(_EXECUTING.releases.remove, release_id)
            try:
                stack.enter_context(
                    persistence_write_lease(
                        str(self.path.parent), f"nexus-{release_id}", OsPersistenceFilesystem(), "NEXUS_BUSY"
                    )
                )
            except ReadOnlyWriteRefused as exc:
                raise ReleaseConflict(release_id) from exc
            except OSError as exc:
                raise JournalError("无法更新本机发布记录。请检查数据文件夹是否允许写入。") from exc
            yield

    def get(self, release_id: str) -> ReleaseRecord:
        with transaction(self.path) as db:
            return _read(db, release_id)

    def list_records(self, account_id: int, *, project_id: str | None = None) -> tuple[ReleaseRecord, ...]:
        with transaction(self.path) as db:
            if db is None:
                return ()
            rows = db.execute(
                """SELECT * FROM releases WHERE account_id=? AND (? IS NULL OR project_id=?)
                ORDER BY created_at DESC, rowid DESC""",
                (account_id, project_id, project_id),
            )
            return tuple(map(decode_record, rows))

    def by_run(self, account_id: int, run_id: str) -> tuple[ReleaseRecord, ...]:
        with transaction(self.path) as db:
            if db is None:
                return ()
            rows = db.execute(
                """SELECT * FROM releases WHERE account_id=?
                AND release_id IN (SELECT release_id FROM events WHERE run_id=?) ORDER BY rowid""",
                (account_id, run_id),
            )
            return tuple(map(decode_record, rows))

    def events(self, release_id: str) -> tuple[ReleaseEvent, ...]:
        with transaction(self.path) as db:
            if db is None:
                return ()
            rows = db.execute(
                """SELECT run_id, step, state, created_at, detail, operator_id, upload_id, file_id, version_id,
                game_scoped_id FROM events WHERE release_id=? ORDER BY rowid""",
                (release_id,),
            )
            return tuple(ReleaseEvent(**row) for row in rows)

    def find_duplicate(self, intent: ReleaseIntent) -> ReleaseRecord | None:
        with transaction(self.path) as db:
            return None if db is None else _duplicate(db, intent)

    def reserve(self, intent: ReleaseIntent, run_id: str) -> ReleaseRecord:
        _validate_run(run_id)
        plan = intent.plan()
        require_confirmation(plan)
        payload = encode_intent(intent)
        with transaction(self.path, write=True) as db:
            _claim(db, intent)
            now = time.time()
            steps = tuple(ReleaseStep(step, "pending", now) for step in intent.steps)
            record = ReleaseRecord(uuid4().hex, run_id, intent, steps, now, now)
            db.execute(
                "INSERT INTO releases VALUES (?,?,?,?,?,?,?,1,?,?,0,'',?,?)",
                (
                    record.release_id,
                    plan.account.account_id,
                    plan.scope.project_id,
                    now,
                    plan.selection.page.mod_id,
                    intent.target,
                    intent.writes_page,
                    plan.archive.sha256,
                    plan.metadata.version,
                    payload,
                    encode_progress(record),
                ),
            )
            _audit(db, record, "release", "reserved")
            return record

    def resume(self, release_id: str, *, previous_run_id: str, run_id: str) -> ReleaseRecord:
        with transaction(self.path, write=True) as db:
            record = _read(db, release_id)
            if record.run_id != previous_run_id or record.status in {"done", "unknown"}:
                raise ReleaseConflict(release_id)
            _claim(db, record.intent, original=record)
            record = _new_run(db, record, run_id)
            db.execute(
                "UPDATE releases SET progress=?,busy=1 WHERE release_id=?", (encode_progress(record), release_id)
            )
            _audit(db, record, "release", "resumed")
            return record

    def begin(
        self, release_id: str, step: str, *, run_id: str, previous_entries: tuple[str, ...] | None = None
    ) -> ReleaseRecord:
        with transaction(self.path, write=True) as db:
            record = _read(db, release_id, busy=True)
            updated = record.begin(step, run_id=run_id, now=time.time(), previous_entries=previous_entries)
            return _save(db, updated, step)

    def note_upload(self, release_id: str, upload_id: str, *, run_id: str) -> ReleaseRecord:
        with transaction(self.path, write=True) as db:
            record = _read(db, release_id, busy=True)
            record.require(run_id, "upload", ("sending",))
            updated = replace(record.receipt("upload", upload_id=upload_id), updated_at=time.time())
            return _save(db, updated, "upload")

    def note_file(
        self, release_id: str, file_id: str, *, run_id: str, version_id: str = "", game_scoped_id: str = ""
    ) -> ReleaseRecord:
        with transaction(self.path, write=True) as db:
            record = _read(db, release_id, busy=True)
            record.require(run_id, "file", ("sending",))
            receipt = record.receipt("file", file_id=file_id, version_id=version_id, game_scoped_id=game_scoped_id)
            return _save(db, replace(receipt, updated_at=time.time()), "file")

    def finish(
        self,
        release_id: str,
        step: str,
        state: str,
        *,
        run_id: str,
        upload_id: str = "",
        file_id: str = "",
        version_id: str = "",
        game_scoped_id: str = "",
        detail: str = "",
    ) -> ReleaseRecord:
        with transaction(self.path, write=True) as db:
            record = _read(db, release_id, busy=True)
            allowed = (
                ("sending", "pending", "failed", "cancelled") if state in {"failed", "cancelled"} else ("sending",)
            )
            record.require(run_id, step, allowed)
            receipt = record.receipt(
                step, upload_id=upload_id, file_id=file_id, version_id=version_id, game_scoped_id=game_scoped_id
            )
            return _save(db, receipt.finish(step, state, now=time.time(), detail=detail), step)

    def reconcile(
        self,
        release_id: str,
        step: str,
        state: str,
        *,
        run_id: str,
        previous_run_id: str,
        file_id: str = "",
        version_id: str = "",
        game_scoped_id: str = "",
        detail: str = "",
        operator_id: int | None = None,
    ) -> ReleaseRecord:
        if state != "done" and not (state == "failed" and operator_id is not None):
            raise NexusError("这一步可能已提交。请先到官网查看，再选择「手动核对」记录结果。")
        with transaction(self.path, write=True) as db:
            record = _read(db, release_id, busy=True)
            record.require(previous_run_id, step, ("sending", "unknown"))
            current = _new_run(db, record, run_id)
            receipt = current.receipt(step, file_id=file_id, version_id=version_id, game_scoped_id=game_scoped_id)
            updated = receipt.finish(step, state, now=time.time(), detail=detail, operator_id=operator_id)
            return _save(db, updated, step, operator_id=operator_id)
