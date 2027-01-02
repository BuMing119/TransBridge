# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One window launch, isolated project visits, and single-source row references."""

from collections.abc import Sequence
from dataclasses import KW_ONLY, dataclass, field
from threading import Event
from uuid import uuid4

from transbridge.application.io import EntryKey
from transbridge.sdk.protocol import MAX_CHANGES, WorkbenchError

MAX_SCOPES = 32
MAX_CAPTURED_KEYS = 200_000


@dataclass(slots=True)
class Grant:
    binding: object
    launch: Sequence[EntryKey]
    _: KW_ONLY
    result_view: bool = True
    window_bound: bool = False
    id: str = field(default_factory=lambda: uuid4().hex)
    revoked: Event = field(default_factory=Event)
    epoch: int = field(default=0, init=False)
    transitioning: bool = field(default=False, init=False)
    target_id: str = field(default_factory=lambda: uuid4().hex, init=False)
    owner_id: str = field(init=False)

    def __post_init__(self):
        self.owner_id = self.id

    def begin_visit(self):
        """Invalidate the previous visit even when the user immediately reopens the same version."""
        self.check()
        if not self.transitioning:
            self.begin_transition()
        self.owner_id = uuid4().hex

    def begin_transition(self) -> None:
        self.check_source(self.epoch)
        self.transitioning = True
        self.epoch += 1
        self.target_id = uuid4().hex
        self.launch = ()

    def finish_transition(self, binding: object) -> None:
        self.binding = binding
        self.transitioning = False

    def check_source(self, epoch: int) -> None:
        self.check()
        if self.transitioning:
            raise WorkbenchError("BUSY", "工作台正在切换目标。", retryable=True)
        if epoch != self.epoch:
            raise WorkbenchError("SOURCE_CHANGED", "当前来源已切换。")

    def check(self) -> None:
        if self.revoked.is_set():
            raise WorkbenchError("BINDING_EXPIRED", "当前连接的授权已失效。")

    def verify(self, binding: object) -> None:
        self.check_source(self.epoch)
        if binding != self.binding:
            if self.window_bound:
                raise WorkbenchError("TARGET_CHANGED", "当前工作台目标已改变。")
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
            raise WorkbenchError("LIMIT_EXCEEDED", f"每批最多可修改 {MAX_CHANGES} 条。")
        count = len(keys) + sum(len(item.keys) for item in self._captures.values())
        if len(self._captures) >= MAX_SCOPES or count > MAX_CAPTURED_KEYS:
            raise WorkbenchError("LIMIT_EXCEEDED", "本次连接的捕获范围数或词条总数将超过上限。")
        ref = uuid4().hex
        self._captures[ref] = Capture(keys, revision, for_edit)
        return {"scope_id": ref, "count": len(keys), "for_edit": for_edit, "partial": False}

    def resolve(self, scope_id: str, revision: object) -> Capture:
        capture = self._captures.get(scope_id)
        if capture is None:
            raise WorkbenchError("SCOPE_DENIED", "词条范围在当前连接中无效。")
        if capture.revision != revision:
            raise WorkbenchError("READ_STALE", "读取版本已变化，捕获范围已失效。")
        return capture
