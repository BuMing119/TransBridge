# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Durable Nexus release identity, progress and recovery contracts."""

from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Protocol

from .contracts import NexusError
from .privacy import safe_detail, validate_public_text

if TYPE_CHECKING:
    from .release_plan import ReleasePlan


class JournalError(NexusError):
    """Local durability is unavailable. Stop all further writes in this run."""


class ReleaseConflict(NexusError):
    """The caller should show the original release, never repeat the request."""

    def __init__(self, release_id: str) -> None:
        super().__init__("已有发布记录。请先刷新查看结果，避免重复发布。")
        self.release_id = release_id


@dataclass(frozen=True, slots=True)
class ReleaseIntent:
    _plan: ReleasePlan = field(repr=False)

    @classmethod
    def from_plan(cls, plan: ReleasePlan) -> ReleaseIntent:
        return cls(plan)

    def plan(self) -> ReleasePlan:
        """Recover the immutable preview, without conveying permission to submit."""
        return self._plan

    @property
    def target(self) -> str:
        file = self._plan.selection.file
        return "file:" + file.file_id if file else "new:" + self._plan.metadata.name.strip().casefold()

    @property
    def steps(self) -> tuple[str, ...]:
        metadata = self._plan.metadata
        steps = ["upload", "file"]
        if metadata.changelog:
            steps.append("changelog")
        if metadata.summary is not None or metadata.page_description is not None:
            steps.append("page")
        return tuple(steps)

    @property
    def writes_page(self) -> bool:
        return self._plan.metadata.sync_version or len(self.steps) > 2


@dataclass(frozen=True, slots=True)
class ReleaseStep:
    step: str
    state: str
    updated_at: float
    detail: str = ""


@dataclass(frozen=True, slots=True)
class ReleaseRecord:
    release_id: str
    run_id: str
    intent: ReleaseIntent
    steps: tuple[ReleaseStep, ...]
    created_at: float
    updated_at: float
    upload_id: str = ""
    file_id: str = ""
    version_id: str = ""
    game_scoped_id: str = ""
    previous_entries: tuple[str, ...] | None = field(default=None, repr=False)

    def state(self, step: str) -> str:
        return next((entry.state for entry in self.steps if entry.step == step), "skipped")

    @property
    def next_step(self) -> ReleaseStep | None:
        return next((entry for entry in self.steps if entry.state != "done"), None)

    @property
    def status(self) -> str:
        step = self.next_step
        if step is None:
            return "done"
        if step.state in {"sending", "unknown"}:
            return "unknown"
        if step.state in {"failed", "cancelled"} and self.state("file") == "done":
            return "partial"
        return step.state

    def require(self, run_id: str, step: str, states: tuple[str, ...]) -> None:
        current = self.next_step
        if current is None or current.step != step or current.state not in states or run_id != self.run_id:
            raise ReleaseConflict(self.release_id)

    def advance(self, step: str, state: str, now: float, detail: str = "") -> ReleaseRecord:
        entry = ReleaseStep(step, state, now, detail)
        return replace(self, steps=tuple(entry if s.step == step else s for s in self.steps), updated_at=now)

    def begin(self, step: str, *, run_id: str, now: float, previous_entries: tuple[str, ...] | None) -> ReleaseRecord:
        self.require(run_id, step, ("pending", "failed", "cancelled"))
        record = self.advance(step, "sending", now)
        if step == "upload":
            return replace(record, upload_id="")
        if step == "changelog":
            if previous_entries is None:
                raise NexusError("未能读取已有的更新日志。请到汉化页面查看后再添加。")
            for entry in previous_entries:
                validate_public_text(entry)
            return replace(record, previous_entries=previous_entries)
        return record

    def receipt(
        self, step: str, *, upload_id: str = "", file_id: str = "", version_id: str = "", game_scoped_id: str = ""
    ) -> ReleaseRecord:
        def verify(current: str, received: str) -> str:
            if received and (not received.strip() or current and current != received):
                raise NexusError("Nexus Mods 返回的结果与发布记录不符。请先到官网查看，勿重复提交。")
            validate_public_text(received)
            return received or current

        if step == "upload":
            return replace(self, upload_id=verify(self.upload_id, upload_id))
        if step == "file":
            file = self.intent.plan().selection.file
            if file and file_id and file.file_id != file_id:
                raise NexusError("Nexus Mods 显示的是另一个文件，请到汉化页面核对。")
            return replace(
                self,
                file_id=verify(self.file_id, file_id),
                version_id=verify(self.version_id, version_id),
                game_scoped_id=verify(self.game_scoped_id, game_scoped_id),
            )
        return self

    def finish(
        self, step: str, state: str, *, now: float, detail: str, operator_id: int | None = None
    ) -> ReleaseRecord:
        if state not in {"done", "unknown", "failed", "cancelled"}:
            raise NexusError("无法确认这一步是否完成，请刷新发布记录。")
        if operator_id is not None:
            if operator_id != self.intent.plan().account.account_id or not detail.strip() or len(detail) > 1024:
                raise NexusError("请用发布时的账号手动核对，并用 1～1024 字说明官网上的结果。")
            validate_public_text(detail)
        else:
            detail = safe_detail(detail)
        if step == "upload" and state == "done" and not self.upload_id:
            raise NexusError("缺少上传记录，无法确认汉化包是否已上传。请勿重复提交。")
        if step == "file":
            if state == "done" and not (self.file_id and self.version_id):
                raise NexusError("缺少文件编号或版本编号。请到汉化页面查看新版本是否已发布。")
            if state in {"failed", "cancelled"} and (self.file_id or self.version_id or self.game_scoped_id):
                raise NexusError("Nexus Mods 上已有这个文件。请先到汉化页面核对版本，勿重复发布。")
        return self.advance(step, state, now, detail)


@dataclass(frozen=True, slots=True)
class ReleaseEvent:
    run_id: str
    step: str
    state: str
    created_at: float
    detail: str
    operator_id: int | None
    upload_id: str
    file_id: str
    version_id: str
    game_scoped_id: str


class ReleaseJournal(Protocol):
    def list_records(self, account_id: int, *, project_id: str | None = None) -> tuple[ReleaseRecord, ...]: ...
    def by_run(self, account_id: int, run_id: str) -> tuple[ReleaseRecord, ...]: ...
    def execution(self, release_id: str) -> AbstractContextManager[None]: ...
    def get(self, release_id: str) -> ReleaseRecord: ...
    def events(self, release_id: str) -> tuple[ReleaseEvent, ...]: ...
    def find_duplicate(self, intent: ReleaseIntent) -> ReleaseRecord | None: ...
    def reserve(self, intent: ReleaseIntent, run_id: str) -> ReleaseRecord: ...
    def resume(self, release_id: str, *, previous_run_id: str, run_id: str) -> ReleaseRecord: ...

    def begin(
        self, release_id: str, step: str, *, run_id: str, previous_entries: tuple[str, ...] | None = None
    ) -> ReleaseRecord: ...

    def note_upload(self, release_id: str, upload_id: str, *, run_id: str) -> ReleaseRecord: ...
    def note_file(
        self, release_id: str, file_id: str, *, run_id: str, version_id: str = "", game_scoped_id: str = ""
    ) -> ReleaseRecord: ...

    def finish(
        self,
        release_id: str,
        step: str,
        state: str,
        *,
        run_id: str,
        upload_id: str = "",
        file_id: str = "",
        version_id: str = "",
        game_scoped_id: str = "",
        detail: str = "",
    ) -> ReleaseRecord: ...

    def reconcile(
        self,
        release_id: str,
        step: str,
        state: str,
        *,
        run_id: str,
        previous_run_id: str,
        file_id: str = "",
        version_id: str = "",
        game_scoped_id: str = "",
        detail: str = "",
        operator_id: int | None = None,
    ) -> ReleaseRecord: ...
