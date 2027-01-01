# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Capture explicit read scopes independently of later view changes."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
import math
from typing import Literal

from .entries import DEFAULT_FIELDS, Entries
from .protocol import MAX_TIMEOUT_MS, WorkbenchError
from .session import Session
from .values import Record


@dataclass(frozen=True, slots=True)
class Capture:
    _session: Session
    scope_id: str
    count: int
    for_edit: bool
    partial: bool

    def scope_for(self, session: Session) -> str:
        if self._session is not session:
            raise WorkbenchError("SCOPE_DENIED", "请使用当前连接已读取的目标。")
        return self.scope_id

    def entries(self, *, fields: Iterable[str] = DEFAULT_FIELDS, page_size: int = 50) -> Iterator[Record]:
        with Entries(self._session).scan(scope=self.scope_id, fields=fields, page_size=page_size) as rows:
            yield from rows


@dataclass(frozen=True, slots=True)
class Context:
    _session: Session

    def snapshot(self) -> Record:
        return self._session.call("context.snapshot", {})

    def capture_selection(self, *, at: Literal["current", "launch"] = "current", for_edit: bool = False) -> Capture:
        """Freeze the actual selection. A capture for proposals must opt into for_edit before reading."""
        result = self._session.call("context.capture_selection", {"at": at, "for_edit": for_edit})
        return Capture(self._session, result.scope_id, result.count, result.for_edit, result.partial)

    def capture_filtered(self, *, expected_view: int) -> Capture:
        result = self._session.call("context.capture_filtered", {"expected_view": expected_view})
        return Capture(self._session, result.scope_id, result.count, result.for_edit, result.partial)


@dataclass(frozen=True, slots=True)
class Events:
    _session: Session

    def changes_since(self, cursor: int, *, timeout: float = 0.0) -> Record:
        """Wait for changes for up to timeout seconds. A gap requires a fresh snapshot."""
        # Leave time in the outer request for the final sample and response.
        max_wait = (MAX_TIMEOUT_MS - 1000) / 1000
        if not 0 <= timeout <= max_wait:
            raise ValueError(f"timeout 必须在 0 到 {max_wait:g} 秒之间。")
        wait_ms = math.ceil(timeout * 1000)
        return self._session.call(
            "events.changes_since",
            {"cursor": cursor, "timeout_ms": wait_ms},
            timeout_ms=wait_ms + 1000,
        )
