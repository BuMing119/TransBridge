# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Open the user's operation journal with a bounded transaction and explicit format."""

from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3

from transbridge.filesystem_paths import native_path, sqlite_uri
from transbridge.sdk.protocol import WorkbenchError

_APPLICATION_ID = 0x5442574F  # TBWO
_SCHEMA = (
    """CREATE TABLE operation(
        grant_id TEXT NOT NULL, operation_id TEXT NOT NULL,
        project_id TEXT NOT NULL, variant_id TEXT NOT NULL, source TEXT NOT NULL,
        project_operation_id TEXT NOT NULL UNIQUE,
        created_at REAL NOT NULL, undo_of TEXT NOT NULL, proposals TEXT NOT NULL,
        revision INTEGER NOT NULL, status TEXT NOT NULL,
        approved TEXT NOT NULL, confirmed TEXT NOT NULL, conflicts TEXT NOT NULL,
        PRIMARY KEY (grant_id, operation_id)
    ) STRICT""",
    "CREATE INDEX history ON operation(project_id, variant_id, source, created_at)",
    """CREATE UNIQUE INDEX inverse ON operation(undo_of)
        WHERE undo_of <> '' AND status NOT IN ('cancelled', 'rejected', 'unchanged')""",
    """CREATE TABLE request(
        grant_id TEXT NOT NULL, operation_id TEXT NOT NULL, request TEXT NOT NULL, target TEXT NOT NULL,
        PRIMARY KEY (grant_id, operation_id),
        FOREIGN KEY(grant_id, target) REFERENCES operation(grant_id, operation_id)
    ) STRICT""",
    "CREATE TABLE revoked(grant_id TEXT PRIMARY KEY) STRICT",
)


@contextmanager
def transaction(
    path: Path, *, write: bool = False, check: Callable[[], None] | None = None
) -> Iterator[sqlite3.Connection | None]:
    try:
        path = native_path(path)
        if not write and not path.exists():
            yield None
            return
        if write:
            path.parent.mkdir(parents=True, exist_ok=True)
        uri = sqlite_uri(path, mode="rwc" if write else "ro")
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            if write:
                db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if check is not None:
                check()
            application_id = db.execute("PRAGMA application_id").fetchone()[0]
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if (application_id, version) == (0, 0) and not db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
                if not write:
                    yield None
                    return
                for statement in _SCHEMA:
                    db.execute(statement)
                db.execute(f"PRAGMA application_id={_APPLICATION_ID}")
                db.execute("PRAGMA user_version=1")
            elif (application_id, version) != (_APPLICATION_ID, 1):
                raise WorkbenchError("OPERATION_STORAGE", "操作记录格式不兼容，请核对本机数据目录和应用版本。")
            yield db
            # A large entry can take the request over budget even after acquiring the lock.
            if check is not None:
                check()
    except (sqlite3.Error, OSError, TypeError, ValueError, KeyError) as exc:
        raise WorkbenchError("OPERATION_STORAGE", "无法读写本机操作记录，请检查数据目录或核对记录完整性。") from exc
