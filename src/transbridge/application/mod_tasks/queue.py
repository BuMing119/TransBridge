# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bounded, window-local task history. Only public JSON crosses a client boundary."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
import logging
from threading import Event, Lock

from . import catalog
from .types import Result, TaskError

_LOG = logging.getLogger(__name__)
_MAX_HISTORY = 64
_MAX_PENDING = 8
_MAX_PREVIEWS = 4
_MAX_RESULT_BYTES = 768 * 1024


@dataclass(frozen=True, slots=True)
class Scope:
    owner: tuple[str, str]
    project: tuple[str, str] | None
    opened: int
    generation: int | None


@dataclass(slots=True)
class Job:
    scope: Scope
    id: str
    action: str
    stopped: Event = field(default_factory=Event)
    progress: str = "正在等待执行"
    status: str = "running"
    result: Result | None = None
    error: dict | None = None
    consumed: bool = False

    def snapshot(self):
        return {
            "id": self.id,
            "action": self.action,
            "status": self.status,
            "progress": self.progress,
            "result": self.result.data if self.result else None,
            "error": self.error,
        }


def _release(result):
    if result is not None and result.cleanup is not None:
        try:
            result.cleanup()
        except Exception as exc:
            _LOG.error("Mod preview cleanup failed (%s)", type(exc).__name__)


class TaskQueue:
    """Serialize actions and cleanup so a running action can safely use an earlier result."""

    def __init__(self):
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mod-task")
        self._jobs: dict[tuple[tuple[str, str], str], Job] = {}
        # The SDK session bounds and checks the original operation payload for each ID.
        self._expired: set[tuple[tuple[str, str], str]] = set()
        self._lock = Lock()
        self._closed = False
        self._draining = False
        self._tail = None

    def _remove(self, key, *, expire=False):
        job = self._jobs.pop(key)
        if expire and job.scope.owner[0] == "codex":
            self._expired.add(key)
        job.stopped.set()
        if job.result and job.result.cleanup:
            self._tail = self._pool.submit(_release, job.result)

    def start(self, job: Job, params: dict, factory: Callable, check: Callable) -> dict:
        catalog.validate(job.action, params)
        key = job.scope.owner, job.id
        with self._lock:
            check()
            if self._closed or self._draining:
                raise TaskError("BINDING_EXPIRED", "工作台正在关闭。")
            if key in self._expired:
                raise TaskError("TASK_EXPIRED", "操作记录已过期，请先核对执行结果，避免重复执行。")
            if current := self._jobs.get(key):
                if current.scope != job.scope or current.action != job.action:
                    raise TaskError("OPERATION_CONFLICT", "原任务的账号、工程或操作与当前不一致。")
                return current.snapshot()
            if sum(item.status == "running" for item in self._jobs.values()) >= _MAX_PENDING:
                raise TaskError("BUSY", "请等待已有任务完成后再试。")
            if len(self._jobs) >= _MAX_HISTORY:
                oldest = next(key for key, item in self._jobs.items() if item.status != "running")
                self._remove(oldest, expire=True)
            self._jobs[key] = job
            self._tail = self._pool.submit(self._work, job, params, factory)
            return job.snapshot()

    def _work(self, job, params, factory):
        result = None
        failure = None
        try:
            run = factory(job)
            run.check()
            self.progress(job, "正在执行")
            result = catalog.execute(run, job.action, params)
            data = json.dumps(result.data, ensure_ascii=False, allow_nan=False).encode("utf-8")
            if len(data) > _MAX_RESULT_BYTES:
                raise TaskError("LIMIT_EXCEEDED", "结果过大，请缩小范围后再查询。已执行的操作请先核对。")
        except TaskError as exc:
            failure = {"code": exc.code, "message": exc.message[:1024]}
        except Exception as exc:
            _LOG.error("Mod task %s failed (%s)", job.action, type(exc).__name__)
            failure = {"code": "TASK_FAILED", "message": "操作未能正常完成，请核对文件和工作台记录后再试。"}
        with self._lock:
            if failure:
                job.error = failure
                job.status = "cancelled" if job.stopped.is_set() or failure["code"] == "CANCELLED" else "failed"
                job.progress = failure["message"]
            elif self._jobs.get((job.scope.owner, job.id)) is job:
                # A cancel arriving after a durable commit cannot turn success into a rollback.
                job.status, job.progress, job.result = "completed", "已完成", result
                if result.cleanup:
                    # Source migration previews pin multiple copies of every translation version.
                    previews = [k for k, item in self._jobs.items() if item.result and item.result.cleanup]
                    for key in previews[:-_MAX_PREVIEWS]:
                        self._remove(key, expire=True)
                return
        _release(result)

    def progress(self, job: Job, text: str):
        with self._lock:
            job.progress = text[:256]

    def status(self, scope: Scope, identifier: str, *, cancel=False, follow=False) -> dict:
        with self._lock:
            job = self._jobs.get((scope.owner, identifier))
            if not job:
                raise TaskError("TASK_NOT_FOUND", "当前会话找不到这项任务，记录可能已过期。")
            account_changed = job.scope.generation is not None and job.scope.generation != scope.generation
            project_changed = job.scope.project != scope.project or (
                job.scope.opened != scope.opened and job.action != "nexus.migrate"
            )
            if (account_changed or project_changed) and not follow:
                if account_changed:
                    raise TaskError("ACCOUNT_CHANGED", "账号已切换，请重新查询。")
                raise TaskError("PROJECT_CHANGED", "工程或翻译版本已变化，请重新查询。")
            if cancel and job.status == "running":
                job.stopped.set()
                job.progress = "已请求取消，正在等待任务结束"
            if account_changed or project_changed:
                # Settle the original assistant effect even if its view has gone away.
                # Do not deliver old project content, errors or progress into the new view.
                return {
                    "id": job.id,
                    "action": job.action,
                    "status": job.status,
                    "result": {"status": "scope_changed"},
                    "error": None,
                    "progress": "",
                }
            return job.snapshot()

    def previous(self, scope: Scope, identifier: str, allowed: tuple[str, ...], *, consume=False) -> Result:
        with self._lock:
            job = self._jobs.get((scope.owner, identifier))
            if (
                not job
                or job.action not in allowed
                or job.scope.project != scope.project
                or job.scope.opened != scope.opened
                or (job.scope.generation is not None and job.scope.generation != scope.generation)
                or job.status != "completed"
                or job.result is None
            ):
                raise TaskError("TASK_NOT_FOUND", "请先在当前会话、工程和账号中完成上一步操作。")
            if job.consumed:
                raise TaskError("TASK_CONSUMED", "该预览已使用，请先核对执行记录，避免重复提交。")
            job.consumed = consume
            # Keep the analysis alive while the client reads successive pages of a large review.
            key = scope.owner, identifier
            self._jobs[key] = self._jobs.pop(key)
            return job.result

    def revoke(self, owner):
        with self._lock:
            for key in list(self._jobs):
                if key[0] == owner:
                    self._remove(key)
            self._expired = {key for key in self._expired if key[0] != owner}

    def discard_previews(self, project, opened):
        with self._lock:
            for key, job in list(self._jobs.items()):
                if job.result and job.result.cleanup and (job.scope.project, job.scope.opened) != (project, opened):
                    self._remove(key, expire=True)

    def drain(self) -> bool:
        """Stop admission and poll the serial worker, including revoked jobs and preview cleanup."""
        with self._lock:
            self._draining = True
            for key, job in list(self._jobs.items()):
                if job.status == "running":
                    job.stopped.set()
                elif job.result and job.result.cleanup:
                    self._remove(key, expire=True)
            return self._tail is None or self._tail.done()

    def resume(self):
        with self._lock:
            self._draining = False

    def close(self):
        with self._lock:
            self._closed = True
            for key in list(self._jobs):
                self._remove(key)
            self._expired.clear()
        self._pool.shutdown(wait=False)
