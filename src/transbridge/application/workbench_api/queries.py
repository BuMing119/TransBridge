# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Page a frozen, already authorized scope on the connection's serial worker."""

from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from itertools import batched
import json
from time import monotonic
from uuid import uuid4

from transbridge.application.io.identity import EntryKey
from transbridge.application.io.mutation import EntrySnapshot
from transbridge.application.preflight.inputs import original_available
from transbridge.sdk.protocol import ENTRY_FIELDS, MAX_CHANGES, MAX_FRAME, MAX_PAGE_SIZE, WorkbenchError

# Reserve the response envelope, request ID, cursor and array delimiters.
_PAGE_BYTES = MAX_FRAME - 1024
_EDIT_FIELDS = frozenset({"original", "translation", "stage"})


@dataclass(frozen=True, slots=True)
class FrozenRow:
    snapshot: EntrySnapshot
    labels: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EntryReader:
    read: Callable[[Sequence[EntryKey]], Iterable[FrozenRow]]
    source: Callable[[], Iterable[FrozenRow]]
    current: Callable[[], bool]


def _ordered(reader: EntryReader, keys: Sequence[EntryKey], page_size: int) -> Iterator[FrozenRow]:
    for batch in batched(keys, page_size):
        requested = dict.fromkeys(batch)
        found = {}
        for row in reader.read(tuple(requested)):
            key = row.snapshot.entry_key
            if key not in requested or key in found:
                raise WorkbenchError("READ_STALE", "读取结果与捕获的词条身份不符。")
            found[key] = row
        if found.keys() != requested.keys():
            raise WorkbenchError("READ_STALE", "部分词条已被移除，捕获范围已失效。")
        for key in batch:
            yield found[key]


def _project(row: FrozenRow, fields: tuple[str, ...], ref: str, editing: frozenset[EntryKey]) -> dict:
    snapshot = row.snapshot
    values = {
        "id": snapshot.legacy_id,
        "key": snapshot.entry_key.local_key,
        "original": snapshot.original,
        "translation": snapshot.translation,
        "stage": snapshot.stage,
        "context": snapshot.context,
        "revision": snapshot.revision.value,
        "labels": list(row.labels),
        "editing": snapshot.entry_key in editing,
    }
    if "identity" in fields:
        values["identity"] = snapshot.entry_key.serialize()
    if "original_known" in fields:
        values["original_known"] = original_available(snapshot)
    return {"ref": ref, **{name: values[name] for name in fields}}


@dataclass(slots=True)
class _Cursor:
    reader: EntryReader
    revision: object
    rows: Iterator[FrozenRow]
    remaining: int | None
    fields: tuple[str, ...]
    page_size: int
    edit_scope: str | None = None
    before: dict[str, EntrySnapshot] = field(default_factory=dict)
    buffered: FrozenRow | None = None
    expires: float = 0.0


class Queries:
    """Keep row handles local to one script. A cursor can only advance once per response."""

    limits = {
        "max_cursors": 8,
        "max_refs": 100_000,
        "max_read_bytes": 128 * 1024 * 1024,
        "cursor_idle_seconds": 60,
        "max_edit_scopes": 32,
        "max_page_size": MAX_PAGE_SIZE,
        "max_changes": MAX_CHANGES,
    }

    def __init__(self) -> None:
        # Share one serialized identity between both indexes. Large scans can
        # release each page's EntryKey and SourceNamespace objects immediately.
        self._keys: dict[str, str] = {}
        self._refs: dict[str, str] = {}
        self._cursors: dict[str, _Cursor] = {}
        self._edits: dict[str, dict[str, EntrySnapshot] | None] = {}
        self._completed_edit = None
        self._bytes = 0

    def ref(self, key: EntryKey) -> str:
        identity = key.serialize()
        if identity in self._refs:
            return self._refs[identity]
        if len(self._refs) >= self.limits["max_refs"]:
            raise WorkbenchError("LIMIT_EXCEEDED", "本次连接的词条引用数已达上限。")
        self._charge(len(identity.encode("utf-8")))
        ref = uuid4().hex
        self._keys[ref] = identity
        self._refs[identity] = ref
        return ref

    def resolve(self, ref: str) -> EntryKey:
        if ref not in self._keys:
            raise WorkbenchError("SCOPE_DENIED", "词条引用在当前连接中无效。")
        return EntryKey.deserialize(self._keys[ref])

    def before(self, scope_id: str) -> dict[str, EntrySnapshot]:
        captured = self._edits.get(scope_id)
        if captured is None:
            raise WorkbenchError("READ_REQUIRED", "当前修改范围缺少完整的词条快照。")
        return dict(captured)

    def _charge(self, size: int) -> None:
        if self._bytes + size > self.limits["max_read_bytes"]:
            raise WorkbenchError("LIMIT_EXCEEDED", "本次连接的读取量将超过上限。")
        self._bytes += size

    def _expire(self) -> None:
        now = monotonic()
        for handle, cursor in tuple(self._cursors.items()):
            if cursor.expires <= now:
                self.close(handle)

    def scan(
        self,
        reader: EntryReader,
        keys: Sequence[EntryKey] | None,
        revision: object,
        *,
        fields: Sequence[str],
        page_size: int = 50,
        editing: frozenset[EntryKey] = frozenset(),
        edit_scope: str | None = None,
    ) -> dict:
        """None denotes an authorized source. An empty key sequence never expands to the source."""
        self._expire()
        if len(self._cursors) >= self.limits["max_cursors"]:
            raise WorkbenchError("LIMIT_EXCEEDED", "当前扫描数已达上限。")
        if type(page_size) is not int or not 1 <= page_size <= MAX_PAGE_SIZE:
            raise WorkbenchError("INVALID_PARAMS", "分页条数无效。")
        if edit_scope is not None:
            if keys is None or len(keys) > MAX_CHANGES:
                raise WorkbenchError("LIMIT_EXCEEDED", "修改范围无效或超出单批条数上限。")
            if len(set(keys)) != len(keys):
                raise WorkbenchError("INVALID_PARAMS", "修改范围包含重复词条。")
            if not _EDIT_FIELDS.issubset(fields):
                raise WorkbenchError("READ_REQUIRED", "缺少修改所需的原文、译文或阶段。")
            if edit_scope in self._edits:
                raise WorkbenchError("READ_STALE", "该修改范围已被读取。")
            if len(self._edits) >= self.limits["max_edit_scopes"]:
                raise WorkbenchError("LIMIT_EXCEEDED", "本次连接的修改批次已达上限。")
            self._edits[edit_scope] = None
        cursor = _Cursor(
            reader,
            revision,
            iter(reader.source()) if keys is None else _ordered(reader, keys, page_size),
            None if keys is None else len(keys),
            tuple(fields),
            page_size,
            edit_scope,
        )
        return self._page(cursor, editing)

    def next(self, cursor: str, revision: object, *, editing: frozenset[EntryKey] = frozenset()) -> dict:
        self._expire()
        pending = self._cursors.pop(cursor, None)
        if pending is None:
            raise WorkbenchError("CURSOR_EXPIRED", "扫描已关闭或过期。")
        if pending.revision != revision:
            raise WorkbenchError("READ_STALE", "工作台内容已改变，本轮读取结果已失效。")
        return self._page(pending, editing)

    def read(
        self,
        reader: EntryReader,
        refs: Sequence[str],
        *,
        fields: Sequence[str],
        editing: frozenset[EntryKey] = frozenset(),
    ) -> dict:
        if len(refs) > MAX_PAGE_SIZE:
            raise WorkbenchError("LIMIT_EXCEEDED", "词条引用数超过单批读取上限。")
        keys = tuple(self.resolve(ref) for ref in refs)
        cursor = _Cursor(reader, None, _ordered(reader, keys, MAX_PAGE_SIZE), len(keys), tuple(fields), MAX_PAGE_SIZE)
        return {"rows": self._page(cursor, editing, allow_split=False)["rows"]}

    def _page(self, cursor: _Cursor, editing: frozenset[EntryKey], *, allow_split: bool = True) -> dict:
        self._completed_edit = None
        if not cursor.fields or not ENTRY_FIELDS.issuperset(cursor.fields):
            raise WorkbenchError("INVALID_PARAMS", "未知的词条字段。")
        rows = []
        size = 0
        while cursor.remaining != 0 and len(rows) < cursor.page_size:
            frozen = cursor.buffered or next(cursor.rows, None)
            if frozen is None:
                if cursor.remaining:
                    raise WorkbenchError("READ_STALE", "选区读取不完整。")
                cursor.remaining = 0
                break
            ref = self.ref(frozen.snapshot.entry_key)
            row = _project(frozen, cursor.fields, ref, editing)
            row_size = len(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1
            if row_size > _PAGE_BYTES:
                raise WorkbenchError("ROW_TOO_LARGE", "单条数据超过传输上限。")
            if size + row_size > _PAGE_BYTES:
                if not allow_split:
                    raise WorkbenchError("FRAME_TOO_LARGE", "本批数据超过传输上限。")
                cursor.buffered = frozen
                break
            size += row_size
            rows.append(row)
            cursor.buffered = None
            if cursor.remaining is not None:
                cursor.remaining -= 1
            if cursor.edit_scope is not None:
                cursor.before[ref] = frozen.snapshot
        if not cursor.reader.current():
            raise WorkbenchError("READ_STALE", "工程存储版本已改变。")
        self._charge(size)
        handle = None
        if cursor.remaining != 0:
            handle = uuid4().hex
            cursor.expires = monotonic() + self.limits["cursor_idle_seconds"]
            self._cursors[handle] = cursor
        elif cursor.edit_scope is not None:
            self._edits[cursor.edit_scope] = cursor.before
            self._completed_edit = cursor.edit_scope
        return {"rows": rows, "cursor": handle}

    def discard_page(self, page: dict):
        """Invalidate only this unreturned page, preserving unrelated completed captures."""
        if cursor := page.get("cursor"):
            self.close(cursor)
        if self._completed_edit is not None:
            self._edits[self._completed_edit] = None
            self._completed_edit = None

    def close(self, cursor: str) -> dict:
        self._cursors.pop(cursor, None)
        return {}

    def discard_edits(self) -> None:
        """Invalidate unpublished evidence, retaining spent scope IDs until disconnect."""
        for handle, cursor in tuple(self._cursors.items()):
            if cursor.edit_scope is not None:
                self.close(handle)
        self._edits = dict.fromkeys(self._edits)

    def clear(self) -> None:
        self._completed_edit = None
        self._cursors.clear()
        self._keys.clear()
        self._refs.clear()
        self._edits.clear()
        self._bytes = 0
