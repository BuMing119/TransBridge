# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Disposable Nexus file observations, separate from user projects and releases."""

from contextlib import closing
from dataclasses import asdict, astuple
import json
from pathlib import Path
import sqlite3

from transbridge.application.nexus.contracts import FileVersion, NexusError
from transbridge.application.nexus.observations import ChainKey, Observation
from transbridge.application.nexus.privacy import validate_public_text
from transbridge.config.storage_location import location_directory
from transbridge.filesystem_paths import sqlite_uri

_CREATE = """
    CREATE TABLE IF NOT EXISTS file_observations (
        account_id INTEGER NOT NULL, page_id INTEGER NOT NULL, mod_id TEXT NOT NULL, file_id TEXT NOT NULL,
        started_at REAL NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(account_id, page_id, mod_id, file_id)
    )
"""


def _validated(key: ChainKey, observation: Observation) -> str:
    stamp = observation.checked_at
    # Keep one day's headroom for local time conversion near year 9999.
    if stamp is not None and (type(stamp) not in (int, float) or not 0 <= stamp < 253_402_214_400):
        raise NexusError("Nexus Mods 检查时间无效，请重新检查。")
    if not isinstance(observation.error, str) or not isinstance(observation.previous_head, str):
        raise NexusError("Nexus Mods 检查缓存格式无效，请重新检查。")
    for item in observation.versions:
        if not all(
            isinstance(value, str)
            for value in (
                item.file_id,
                item.version_id,
                item.version,
                item.position,
                item.name,
                item.category,
                item.uploaded_at,
            )
        ):
            raise NexusError("Nexus Mods 文件版本缓存格式无效，请重新检查。")
        if (item.game_scoped_id is not None and not isinstance(item.game_scoped_id, str)) or (
            item.size_in_bytes is not None and (type(item.size_in_bytes) is not int or item.size_in_bytes < 0)
        ):
            raise NexusError("Nexus Mods 文件编号或大小无效，请重新检查。")
    payload = json.dumps(asdict(observation), ensure_ascii=False, allow_nan=False)
    if "://" in payload:
        raise NexusError("Nexus Mods 检查结果包含可疑链接，已跳过缓存。")
    validate_public_text(payload)
    validate_public_text(key.mod_id)
    validate_public_text(key.file_id)
    if any(item.file_id != key.file_id for item in observation.versions):
        raise NexusError("Nexus Mods 检查结果与所选文件不匹配。")
    return payload


class CheckCache:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else location_directory() / "nexus" / "checks.sqlite3"

    def get(self, key: ChainKey) -> Observation:
        if not self.path.is_file():
            return Observation()
        try:
            with closing(sqlite3.connect(sqlite_uri(self.path, mode="ro"), uri=True, timeout=2)) as db:
                row = db.execute(
                    "SELECT payload FROM file_observations WHERE account_id=? AND page_id=? AND mod_id=? AND file_id=?",
                    astuple(key),
                ).fetchone()
            if not row:
                return Observation()
            data = json.loads(row[0])
            versions = tuple(FileVersion(**item) for item in data.pop("versions"))
            observation = Observation(versions, **data)
            _validated(key, observation)
            return observation
        except (sqlite3.Error, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise NexusError("无法读取 Nexus Mods 检查缓存，请清除缓存后重新检查。") from exc

    def put(self, key: ChainKey, observation: Observation, *, started_at: float) -> None:
        # A file list has no signed URL or credential fields. Refuse even a
        # misplaced link or credential in a free-text display field.
        payload = _validated(key, observation)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
                db.execute(_CREATE)
                db.execute(
                    """INSERT INTO file_observations VALUES (?,?,?,?,?,?)
                    ON CONFLICT DO UPDATE SET started_at=excluded.started_at, payload=excluded.payload
                    WHERE excluded.started_at >= file_observations.started_at""",
                    (*astuple(key), started_at, payload),
                )
        except (OSError, sqlite3.Error) as exc:
            raise NexusError("无法保存 Nexus Mods 检查缓存，请检查存储目录及剩余空间。") from exc

    def clear(self, *, account_id: int | None = None) -> None:
        if not self.path.is_file():
            return
        try:
            with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
                db.execute("DELETE FROM file_observations WHERE ? IS NULL OR account_id=?", (account_id, account_id))
        except sqlite3.Error as exc:
            raise NexusError("无法清除 Nexus Mods 检查缓存，请检查存储目录。") from exc
