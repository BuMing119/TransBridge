# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Lazy, version-bound reads. Only one response page is held at a time."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Self

from .protocol import WorkbenchError
from .session import Session
from .values import Record, as_list

DEFAULT_FIELDS = ("original", "translation", "stage", "editing")


class Scan(Iterator[Record]):
    def __init__(self, session: Session, params: dict):
        self._session = session
        self._params = params
        self._rows = iter(())
        self._cursor: str | None = None
        self._started = False
        self._closed = False
        self._failed = False

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        try:
            self.close()
        except WorkbenchError as error:
            if exc is None:
                raise
            exc.add_note(f"释放游标失败（{error.code}）。")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._rows = iter(())
        if self._cursor is not None and not self._session.closed:
            self._session.call("entries.close", {"cursor": self._cursor})

    def __next__(self) -> Record:
        if self._failed:
            raise WorkbenchError("READ_STALE", "上次分页读取未完成，请丢弃该轮结果并重新扫描。")
        while not self._closed:
            if (row := next(self._rows, None)) is not None:
                return row
            if self._started and self._cursor is None:
                break
            self._failed = True
            if not self._started:
                self._started = True
                page = self._session.call("entries.scan", self._params)
            else:
                page = self._session.call("entries.next", {"cursor": self._cursor})
            if not isinstance(page.get("rows"), tuple) or not all(isinstance(item, Record) for item in page.rows):
                raise WorkbenchError("INVALID_RESPONSE", "工作台返回了无效的词条页。")
            if "cursor" not in page or (page.cursor is not None and not isinstance(page.cursor, str)):
                raise WorkbenchError("INVALID_RESPONSE", "工作台返回了无效的游标。")
            self._cursor = page.cursor
            self._rows = iter(page.rows)
            self._failed = False
        raise StopIteration


@dataclass(frozen=True, slots=True)
class Entries:
    _session: Session

    def scan(self, *, scope: str, fields: Iterable[str] = DEFAULT_FIELDS, page_size: int = 50) -> Scan:
        """Use as a context manager. Discard all accumulated values if a page raises READ_STALE."""
        return Scan(self._session, {"scope": scope, "fields": as_list(fields), "page_size": page_size})

    def read(self, refs: Iterable[str], *, fields: Iterable[str] = DEFAULT_FIELDS) -> tuple[Record, ...]:
        params = {"refs": as_list(refs), "fields": as_list(fields)}
        return self._session.call("entries.read", params).rows
