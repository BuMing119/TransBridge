# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One launch binds one source. Captures preserve the targets of individual queries."""

from collections.abc import Sequence
from dataclasses import KW_ONLY, dataclass, field
from threading import Event
from uuid import uuid4

from transbridge.application.io import EntryKey
from transbridge.sdk.protocol import MAX_CHANGES, WorkbenchError

MAX_SCOPES = 32
MAX_CAPTURED_KEYS = 200_000


@dataclass(frozen=True, slots=True)
class Grant:
    binding: object
    launch: Sequence[EntryKey]
    _: KW_ONLY
    result_view: bool = True
    id: str = field(default_factory=lambda: uuid4().hex)
    revoked: Event = field(default_factory=Event)

    def check(self) -> None:
        if self.revoked.is_set():
            raise WorkbenchError("BINDING_EXPIRED", "授权已失效，请从原工作台重新连接。")

    def verify(self, binding: object) -> None:
        if binding != self.binding:
            self.revoked.set()
        self.check()


@dataclass(frozen=True, slots=True)
class Capture:
    keys: Sequence[EntryKey]
    revision: object
    for_edit: bool


class Scopes:
    """Keep immutable selections and filter results local to one script."""

    def __init__(self):
        self._captures: dict[str, Capture] = {}

    def release_captures(self):
        self._captures.clear()

    def capture(self, keys: Sequence[EntryKey], revision: object, *, for_edit: bool) -> dict:
        if for_edit and len(keys) > MAX_CHANGES:
            raise WorkbenchError("LIMIT_EXCEEDED", f"每批最多可修改 {MAX_CHANGES} 条，请分批处理。")
        count = len(keys) + sum(len(item.keys) for item in self._captures.values())
        if len(self._captures) >= MAX_SCOPES or count > MAX_CAPTURED_KEYS:
            raise WorkbenchError("LIMIT_EXCEEDED", "捕获的范围过多，请重新连接后分批处理。")
        ref = uuid4().hex
        self._captures[ref] = Capture(keys, revision, for_edit)
        return {"scope_id": ref, "count": len(keys), "for_edit": for_edit, "partial": False}

    def resolve(self, scope_id: str, revision: object) -> Capture:
        capture = self._captures.get(scope_id)
        if capture is None:
            raise WorkbenchError("SCOPE_DENIED", "词条范围无效，请在当前连接重新捕获。")
        if capture.revision != revision:
            raise WorkbenchError("READ_STALE", "读取版本已变化，请重新捕获范围。")
        return capture
