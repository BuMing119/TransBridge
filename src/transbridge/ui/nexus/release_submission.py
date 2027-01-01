# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Cross the single approval boundary only after checking for an earlier submission."""

from __future__ import annotations

from collections.abc import Callable
from time import monotonic

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QWidget

from transbridge.application.nexus.batch import BatchResult, plan_batch, publish_batch
from transbridge.application.nexus.contracts import NexusError
from transbridge.application.nexus.journal import ReleaseRecord
from transbridge.application.nexus.release_plan import ReleasePlan, ReleaseScope, confirm

from .presentation import human_size
from .release_review import ReleaseReview, prepare_review


def matches_scope(artifact: ReleaseScope, current: ReleaseScope) -> bool:
    if artifact.generation != current.generation:
        return False
    return artifact.project_id is None or (
        artifact.project_id == current.project_id
        and artifact.project_revision == current.project_revision
        and artifact.translation_version == current.translation_version
        and artifact.variant_revision == current.variant_revision
    )


def _result_message(result: ReleaseRecord) -> str:
    step = result.next_step
    change = "更新日志" if step and step.step == "changelog" else "汉化页面"
    state = {
        "done": "文件已发布",
        "partial": f"汉化包已发布，{change}没能保存。可在发布记录中重试。",
        "unknown": "暂时无法确认是否已发布，请先查看发布记录，别重复上传。",
        "pending": "尚未发布，请查看发布记录。",
        "failed": "发布失败，请查看发布记录。",
        "cancelled": "已取消。可在发布记录中查看进度。",
    }.get(result.status, "请查看发布记录。")
    if result.state("file") == "done":
        if result.status == "unknown":
            state = f"汉化包已发布，请查看发布记录，确认{change}是否已保存。"
        elif result.status == "pending":
            state = f"汉化包已发布，{change}尚未保存。请查看发布记录。"
    if step and step.detail:
        state += f"\n{step.detail}"
    return state


def _batch_summary(results: tuple[BatchResult, ...], count: int) -> str:
    lines = []
    for item in results:
        action = _result_message(item.record) if item.record else item.error
        lines.append(f"{item.plan.metadata.name} · {action}")
    if len(results) < count:
        lines.append(f"已取消，尚有 {count - len(results)} 项未开始。")
    return "\n".join(lines)


class _ReleaseProgress(QObject):
    """Keep emitting into an unowned channel if the window closes during a write."""

    updated = pyqtSignal(int, str)


class ReleaseSubmission(QObject):
    status_changed = pyqtSignal(str)
    record_available = pyqtSignal(str)
    batch_finished = pyqtSignal()

    def __init__(
        self, parent: QWidget, *, jobs, service, context: Callable, on_result: Callable, display_names: Callable
    ) -> None:
        super().__init__(parent)
        self._jobs = jobs
        self._service = service
        self._context = context
        self._on_result = on_result
        self._display_names = display_names
        self._epoch = 0
        self._dialog: ReleaseReview | None = None
        self._cancel: Callable | None = None
        self.busy = False
        self._progress = _ReleaseProgress()
        self._progress.updated.connect(self._report_progress)

    def _report_progress(self, epoch: int, text: str) -> None:
        if epoch == self._epoch and self.busy:
            self.status_changed.emit(text)

    def reset(self) -> None:
        """Detach this view. TaskRuntime and the journal still own any dispatched write."""
        self._epoch += 1
        self.busy = False
        self._cancel = None
        dialog, self._dialog = self._dialog, None
        if dialog is not None:
            dialog.reject()

    def cancel(self) -> None:
        if self._dialog is not None:
            self._dialog.reject()
        elif self._cancel:
            self.status_changed.emit("正在取消，请在发布记录中查看进度。")
            self._cancel()

    def _finish(self, epoch: int, text: str) -> None:
        if epoch == self._epoch:
            self.reset()
            self.status_changed.emit(text)

    def start(self, plans: tuple[ReleasePlan, ...], *, batch: bool = False) -> None:
        if self.busy:
            return
        epoch = self._epoch
        context = self._context()
        account, scope = context
        if any(plan.account != account or not matches_scope(plan.scope, scope) for plan in plans):
            self._finish(epoch, "账号、工程或翻译版本已变化，请重新选择汉化页面和汉化包。")
            return
        try:
            service = self._service()
            plans = plan_batch(plans)
        except NexusError as exc:
            self._finish(epoch, str(exc))
            return
        names = tuple(self._display_names(plan.scope) for plan in plans)
        self.busy = True
        self.status_changed.emit("正在检查已有发布记录…")

        def check(cancelled, progress):
            summaries = []
            for plan, display in zip(plans, names, strict=True):
                if cancelled():
                    raise NexusError("检查已取消，未提交。")
                previous = service.conflict(plan)
                if previous:
                    return previous.run_id, ()
                summaries.append(prepare_review(plan, **display))
            return None, tuple(summaries)

        def checked(value):
            if epoch != self._epoch:
                return
            run_id, summaries = value
            if context != self._context():
                self._finish(epoch, "当前工程或账号已更改，请重新核对。")
            elif run_id is not None:
                self._finish(epoch, "已有相同的发布记录，请先查看结果。")
                self._on_result(run_id)
            else:
                self._dialog = ReleaseReview(self.parent(), summaries)
                self._dialog.rejected.connect(lambda: self._reject(epoch))
                self._dialog.accepted.connect(lambda: self._dispatch(epoch, context, service, plans, batch))
                self._dialog.open()

        cancel_check = self._jobs.submit("核对发布记录", check, checked, lambda error: self._finish(epoch, error))

        def cancel_review():
            # A completed read may still have its GUI callback in the queue.
            self._finish(epoch, "检查已取消，未提交。")
            cancel_check()

        if epoch == self._epoch:
            self._cancel = cancel_review

    def _reject(self, epoch: int) -> None:
        if epoch == self._epoch:
            self._dialog = None
            self._finish(epoch, "已返回编辑，未提交。")

    def _dispatch(self, epoch, context, service, plans, batch) -> None:
        if epoch != self._epoch:
            return
        self._dialog = None
        if context != self._context():
            self._finish(epoch, "账号、工程或翻译版本已变化，原确认失效。请重新核对。")
            return
        self.status_changed.emit("正在检查汉化页面…")
        report = self._progress

        def publish(cancelled, progress):
            confirmed = tuple(confirm(plan, accepted=True) for plan in plans)
            last_seen = ("", 0.0)

            def submit(item):
                return service.publish(item, cancelled=cancelled, progress=advance, run_id=progress.run_id)

            def advance(label, current, total):
                nonlocal last_seen
                now = monotonic()
                if last_seen[0] == label and current != total and now - last_seen[1] < 0.1:
                    return
                last_seen = label, now
                progress(label, current, total)
                report.updated.emit(epoch, f"{label} · {human_size(current)} / {human_size(total)}" if total else label)

            return publish_batch(confirmed, submit, cancelled=cancelled) if batch else submit(confirmed[0])

        def done(result):
            if epoch != self._epoch:
                return
            if batch:
                record = next((item.record for item in result if item.record), None)
                self.batch_finished.emit()
                self._finish(epoch, _batch_summary(result, len(plans)))
            else:
                record = result
                self._finish(epoch, _result_message(result))
            if record:
                self.record_available.emit(record.run_id)

        self._cancel = self._jobs.submit(
            "发布汉化到 Nexus Mods",
            publish,
            done,
            lambda error: self._finish(epoch, error),
            job_type="nexus.release",
        )
