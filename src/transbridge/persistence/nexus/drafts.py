# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Local, account-scoped editing drafts and one reusable personal preset."""

from contextlib import closing, contextmanager
from dataclasses import asdict, fields, replace
import json
from pathlib import Path
import sqlite3

from transbridge.application.nexus.contracts import NexusError
from transbridge.application.nexus.drafts import DraftTarget, ReleaseDraft, ReleasePreset
from transbridge.application.nexus.privacy import validate_public_text
from transbridge.config.storage_location import location_directory


class DraftStore:
    def __init__(self, path: Path | None = None):
        self._path = path or location_directory() / "nexus" / "drafts.sqlite3"

    @contextmanager
    def _database(self):
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self._path)) as db, db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS release_drafts "
                    "(target TEXT PRIMARY KEY, destination TEXT NOT NULL, payload TEXT NOT NULL)"
                )
                yield db
        except (OSError, sqlite3.Error) as exc:
            raise NexusError("无法读写本机发布草稿，请检查数据目录权限和剩余空间。") from exc

    def save(self, target: DraftTarget, draft: ReleaseDraft) -> None:
        self._put(_key(target), draft, ReleaseDraft, destination=_key(replace(target, source_ids=(), scheme_id=None)))

    def load(self, target: DraftTarget, *, without_receipt: bool = False) -> ReleaseDraft | None:
        # A restarted editor no longer has the original export receipt. Only
        # recover a unique draft for that project, translation and remote file.
        use_destination = (
            without_receipt and bool(target.project_id) and not target.source_ids and target.scheme_id is None
        )
        return self._get(_key(target), ReleaseDraft, by_destination=use_destination)

    def save_preset(self, preset: ReleasePreset) -> None:
        self._put("preset", preset, ReleasePreset)

    def load_preset(self) -> ReleasePreset | None:
        return self._get("preset", ReleasePreset)

    def _put(self, key: str, item: ReleaseDraft | ReleasePreset, model, *, destination: str = "") -> None:
        values = asdict(item)
        _validate(values, model)
        with self._database() as db:
            db.execute(
                "INSERT INTO release_drafts VALUES (?, ?, ?) "
                "ON CONFLICT(target) DO UPDATE SET payload=excluded.payload",
                (key, destination, json.dumps(values, ensure_ascii=False)),
            )

    def _get(self, key, model, *, by_destination=False):
        if not self._path.exists():
            return None
        query = (
            "SELECT payload FROM release_drafts WHERE destination=? LIMIT 2"
            if by_destination
            else "SELECT payload FROM release_drafts WHERE target=?"
        )
        with self._database() as db:
            rows = db.execute(query, (key,)).fetchall()
        if not rows:
            return None
        if len(rows) > 1:
            raise NexusError("找到多个方案的草稿。请先选择对应方案导出的汉化包。")
        try:
            values = json.loads(rows[0][0])
        except (TypeError, ValueError) as exc:
            raise NexusError("无法打开草稿，请重新保存。") from exc
        _validate(values, model)
        return model(**values)


def _key(target: DraftTarget) -> str:
    if type(target) is not DraftTarget:
        raise NexusError("请重新选择汉化页面和文件。")
    key = json.dumps(asdict(target), ensure_ascii=False, sort_keys=True)
    validate_public_text(key)
    return key


def _validate(values: dict, model: type[ReleaseDraft] | type[ReleasePreset]) -> None:
    if not isinstance(values, dict) or set(values) != {field.name for field in fields(model)}:
        raise NexusError("草稿格式不正确，请重新保存。")
    for value in values.values():
        if not isinstance(value, str) or "\x00" in value:
            raise NexusError("本机发布草稿的内容不正确，请重新保存。")
        validate_public_text(value)
