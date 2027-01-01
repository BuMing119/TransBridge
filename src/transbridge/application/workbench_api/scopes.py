# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One launch grants access to immutable targets, independent of later table selection."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from threading import Event
from time import monotonic
from uuid import uuid4

from transbridge.application.io import EntryKey
from transbridge.sdk.protocol import MAX_CHANGES, WorkbenchError

MAX_SCOPES = 32
MAX_CAPTURED_KEYS = 200_000
GRANT_SECONDS = 3600


@dataclass(frozen=True, slots=True)
class Grant:
    binding: object
    scope: str
    launch: Sequence[EntryKey]
    filtered: Sequence[EntryKey] | None = None
    control: bool = False
    references: bool = False
    propose: bool = False
    result_view: bool = True
    id: str = field(default_factory=lambda: uuid4().hex)
    deadline: float = field(default_factory=lambda: monotonic() + GRANT_SECONDS)
    revoked: Event = field(default_factory=Event)

    def check(self) -> None:
        if self.revoked.is_set() or monotonic() >= self.deadline:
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


def deny() -> None:
    raise WorkbenchError("SCOPE_DENIED", "操作超出本次共享范围，请在工作台核对授权。")


class Scopes:
    """Owned by the connection reader. Expand a frozen launch selection off the UI thread."""

    def __init__(self, grant: Grant):
        self.grant = grant
        if grant.scope == "source":
            self.allowed = None
        elif grant.scope == "selection":
            self.allowed = frozenset(grant.launch)
        elif grant.scope == "filtered" and grant.filtered is not None:
            self.allowed = frozenset(grant.filtered)
        else:
            deny()
        self._captures: dict[str, Capture] = {}

    def visible(self, key: EntryKey) -> bool:
        return self.allowed is None or key in self.allowed

    def release_captures(self):
        self._captures.clear()

    def restrict(self, keys: Sequence[EntryKey], *, filtered: bool = False) -> Sequence[EntryKey]:
        if self.allowed is None:
            return keys
        if filtered:
            return tuple(key for key in keys if self.visible(key))
        if not all(self.visible(key) for key in keys):
            deny()
        return keys

    def capture(self, keys: Sequence[EntryKey], revision: object, *, for_edit: bool) -> dict:
        if for_edit:
            if not self.grant.propose:
                deny()
            if len(keys) > MAX_CHANGES:
                raise WorkbenchError("LIMIT_EXCEEDED", "请缩小本次送审的选区。")
        count = len(keys) + sum(len(item.keys) for item in self._captures.values())
        if len(self._captures) >= MAX_SCOPES or count > MAX_CAPTURED_KEYS:
            raise WorkbenchError("LIMIT_EXCEEDED", "捕获的范围过多，请重新连接后分批处理。")
        ref = uuid4().hex
        self._captures[ref] = Capture(keys, revision, for_edit)
        return {"scope_id": ref, "count": len(keys), "for_edit": for_edit, "partial": self.allowed is not None}

    def resolve(self, scope_id: str, revision: object) -> Capture:
        capture = self._captures.get(scope_id)
        if capture is None:
            deny()
        if capture.revision != revision:
            raise WorkbenchError("READ_STALE", "读取版本已变化，请重新捕获范围。")
        return capture
