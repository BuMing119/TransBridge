# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Deliver TaskRuntime results to the originating window and credential generation."""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import uuid4

from PyQt6.QtCore import QObject, Qt, pyqtSignal

from transbridge.application.nexus.batch import BatchResult
from transbridge.application.nexus.contracts import NexusError
from transbridge.application.nexus.journal import ReleaseRecord
from transbridge.application.nexus.privacy import safe_detail
from transbridge.application.tasks import (
    JobEventType,
    JobSpec,
    JobState,
    OwnerRef,
    TaskCancelled,
    TaskEventFilter,
    TaskRuntime,
    TransitionError,
)

_MISSING = object()


@dataclass(slots=True)
class _Delivery:
    done: Callable
    failed: Callable[[str], None]
    generation: int | None
    value: object = _MISSING
    error: str = ""


@dataclass(frozen=True, slots=True)
class _Progress:
    run_id: str
    update: Callable[[dict], object]

    def __call__(self, stage: str, current: int, total: int) -> None:
        self.update({"stage": safe_detail(stage), "current": current, "total": total})

    def record_outcome(self, value) -> None:
        if isinstance(value, ReleaseRecord):
            records = [value]
        elif isinstance(value, tuple) and value and all(isinstance(item, BatchResult) for item in value):
            records = [item.record for item in value]
        else:
            return
        if all(record and record.status == "done" for record in records):
            return
        if any(record and record.state("file") == "done" for record in records):
            self.update({"operation_outcome": "partial"})
        elif all(record and record.status == "cancelled" for record in records):
            raise TaskCancelled()
        else:
            raise NexusError("还不能确定是否发布成功，请先查看发布记录。")


class NexusJobs(QObject):
    """Keep transient payloads out of persisted task summaries and exception traces."""

    _finished = pyqtSignal(object)

    def __init__(
        self, parent: QObject, tasks: TaskRuntime, owner: Callable[[], OwnerRef], generation: Callable[[], int]
    ) -> None:
        super().__init__(parent)
        self._tasks = tasks
        self._owner = owner
        self._generation = generation
        self._expected = ContextVar[int | None]("nexus_generation", default=None)
        self._pending: dict[str, _Delivery] = {}
        self._finished.connect(self._deliver, Qt.ConnectionType.QueuedConnection)
        self._events = tasks.subscribe(
            self._terminal, event_filter=TaskEventFilter(event_types=frozenset({JobEventType.FINISHED}))
        )
        self.destroyed.connect(self._events.close)

    def _terminal(self, event) -> None:
        if event.snapshot.ref.run_id in self._pending:
            self._finished.emit(event.snapshot)

    def _deliver(self, snapshot) -> None:
        result = self._pending.pop(snapshot.ref.run_id, None)
        if result is None or result.generation is not None and result.generation != self._generation():
            return
        if result.value is not _MISSING:
            result.done(result.value)
        elif snapshot.state is JobState.CANCELLED:
            suffix = (
                "请查看发布记录，确认哪些内容已发到网站。" if snapshot.specification.job_type == "nexus.release" else ""
            )
            result.failed(f"任务已取消。{suffix}")
        else:
            result.failed(result.error or "任务未能启动，请稍后重试。")

    def generation(self) -> int:
        expected = self._expected.get()
        return self._generation() if expected is None else expected

    def submit(self, title: str, work, done, failed, *, job_type: str = "nexus.query") -> Callable[[], None]:
        owner = self._owner()
        generation = None if job_type == "nexus.package" else self._generation()
        delivery = _Delivery(done, failed, generation)
        spec = JobSpec(job_type, job_type, uuid4().hex, display_name=safe_detail(title))
        try:
            ref = self._tasks.submit(spec, owner).ref
        except RuntimeError:
            failed("任务中心正在关闭，无法启动新任务。")
            return lambda: None
        self._pending[ref.run_id] = delivery
        progress = _Progress(ref.run_id, lambda data: self._tasks.update_progress(ref, owner, data))

        def execute(token):
            marker = self._expected.set(generation)
            try:
                token.raise_if_cancelled()
                if generation is not None and generation != self._generation():
                    raise TaskCancelled()
                delivery.value = work(lambda: token.is_cancelled, progress)
                progress.record_outcome(delivery.value)
            except TaskCancelled:
                raise
            except Exception as exc:
                # The runtime persists diagnostics. Transport exceptions can carry full request URLs.
                if isinstance(exc, NexusError):
                    delivery.error = safe_detail(str(exc))
                elif job_type == "nexus.release":
                    delivery.error = "发布中断，请先查看发布记录，确认哪些内容已发到网站。"
                elif isinstance(exc, OSError):
                    delivery.error = "无法读取或保存文件，请检查文件位置、权限和可用空间。"
                else:
                    delivery.error = f"“{spec.display_name}”没有完成，请稍后重试。"
                raise NexusError(delivery.error) from exc
            finally:
                self._expected.reset(marker)

        def cancel():
            try:
                self._tasks.cancel(ref, owner)
            except TransitionError:
                snapshot = self._tasks.get(ref, owner)
                if not snapshot.is_terminal and snapshot.state is not JobState.CANCELLING:
                    raise

        try:
            self._tasks.schedule(ref, owner, execute)
        except RuntimeError:
            # A backend start failure also emits FINISHED. Consume the callback only once.
            if self._pending.pop(ref.run_id, None) is not None:
                failed("无法启动后台任务，请检查可用资源后重试。")
        return cancel

    def close(self) -> None:
        self._events.close()
        self._pending.clear()
