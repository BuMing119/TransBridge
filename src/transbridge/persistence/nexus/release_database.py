# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Short, durable local transactions. No connection is held across an HTTP call."""

from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3

from transbridge.application.nexus.journal import JournalError
from transbridge.filesystem_paths import native_path, sqlite_uri

_APPLICATION_ID = 0x54424E52  # TBNR
_SCHEMA = (
    """CREATE TABLE releases (
        release_id TEXT PRIMARY KEY, account_id INTEGER NOT NULL, project_id TEXT, created_at REAL NOT NULL,
        mod_id TEXT NOT NULL, target TEXT NOT NULL, writes_page INTEGER NOT NULL, busy INTEGER NOT NULL,
        archive TEXT NOT NULL, version TEXT NOT NULL, published INTEGER NOT NULL, actual_file_id TEXT NOT NULL,
        intent TEXT NOT NULL, progress TEXT NOT NULL
    ) STRICT""",
    "CREATE INDEX history ON releases(account_id,project_id,created_at)",
    "CREATE INDEX destination ON releases(mod_id,target)",
    "CREATE UNIQUE INDEX target_lock ON releases(mod_id,target) WHERE busy=1",
    "CREATE UNIQUE INDEX page_lock ON releases(mod_id) WHERE writes_page=1 AND busy=1",
    """CREATE TABLE events (
        release_id TEXT NOT NULL REFERENCES releases(release_id), run_id TEXT NOT NULL, step TEXT NOT NULL,
        state TEXT NOT NULL, created_at REAL NOT NULL, detail TEXT NOT NULL, operator_id INTEGER,
        upload_id TEXT NOT NULL, file_id TEXT NOT NULL, version_id TEXT NOT NULL, game_scoped_id TEXT NOT NULL
    ) STRICT""",
    "CREATE INDEX audit ON events(release_id)",
    "CREATE INDEX runs ON events(run_id)",
)


@contextmanager
def transaction(path: Path, *, write: bool = False) -> Iterator[sqlite3.Connection | None]:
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
            app_id = db.execute("PRAGMA application_id").fetchone()[0]
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if (app_id, version) == (0, 0) and not db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
                if not write:
                    yield None
                    return
                for sql in _SCHEMA:
                    db.execute(sql)
                db.execute(f"PRAGMA application_id={_APPLICATION_ID}")
                db.execute("PRAGMA user_version=1")
            elif (app_id, version) != (_APPLICATION_ID, 1):
                raise JournalError("当前版本无法打开这份发布记录。请检查数据文件夹和 TransBridge 版本。")
            yield db
    except (sqlite3.Error, OSError, TypeError, ValueError, KeyError, OverflowError) as exc:
        raise JournalError("无法读写本机发布记录。请检查磁盘空间和文件夹权限，重新发布前先到官网查看结果。") from exc
