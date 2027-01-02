# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Stage result fragments off-thread. Only complete, validated sets reach the table."""

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from threading import Event

from transbridge.sdk.protocol import WorkbenchError

from .ports import WorkbenchPort
from .read_wait import read_when_ready


@dataclass(slots=True)
class ViewJob:
    future: Future
    cancelled: Event


class ViewOperations:
    def __init__(self, port: WorkbenchPort):
        self._port = port
        self._batches: dict[str, dict[int, tuple]] = {}
        self._revisions = {}
        self._published: dict[str, dict[int, tuple]] = {}
        self._jobs: dict[str, ViewJob] = {}
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="workbench-view")

    def close(self):
        self._executor.shutdown(wait=False, cancel_futures=True)

    def disconnected(self):
        self._batches.clear()
        self._revisions.clear()
        for job in self._jobs.values():
            if not job.future.done():
                job.cancelled.set()

    def has(self, identifier):
        return identifier in self._jobs

    def status(self, identifier, queries):
        job = self._jobs[identifier]
        if not job.future.done():
            return {"id": identifier, "status": "pending"}
        result = job.future.result().copy()
        focus = result.pop("focus", None)
        return {
            **result,
            "focused_ref": None if focus is None else queries.ref(focus),
            "id": identifier,
            "status": "completed",
        }

    def cancel(self, identifier, queries):
        self._jobs[identifier].cancelled.set()
        return self.status(identifier, queries)

    def _stage(self, params, context):
        batch, index = params["batch_id"], params["index"]
        keys = tuple(context.queries.resolve(ref) for ref in params["refs"])
        if batch in self._published:
            if self._published[batch].get(index) != keys:
                raise WorkbenchError("OPERATION_CONFLICT", "已发布批次不能替换结果。")
            return
        context.check_results(params["refs"])
        if self._revisions.setdefault(batch, context.analysis_revision) != context.analysis_revision:
            raise WorkbenchError("READ_STALE", "结果分片来自不同的读取版本。")
        parts = self._batches.setdefault(batch, {})
        if index in parts:
            if parts[index] != keys:
                raise WorkbenchError("OPERATION_CONFLICT", "结果分片已存在，内容与本次不同。")
            return
        if sum(len(items) for blocks in self._batches.values() for items in blocks.values()) + len(keys) > 100_000:
            raise WorkbenchError("LIMIT_EXCEEDED", "暂存结果超过 100000 条。")
        parts[index] = keys

    def _targets(self, method, params, context):
        queries = context.queries
        if method == "workbench.focus":
            return (queries.resolve(params["ref"]),)
        if "batch_id" in params:
            batch = params["batch_id"]
            parts = self._batches.get(batch, {})
            if len(parts) != params["parts"] or set(parts) != set(range(len(parts))):
                raise WorkbenchError("INCOMPLETE_RESULTS", "结果分片不完整，原视图已保留。")
            context.check_results(())
            if self._revisions[batch] != context.analysis_revision:
                raise WorkbenchError("READ_STALE", "结果分片已过期。")
            del self._revisions[batch]
            self._published[batch] = self._batches.pop(batch)
            return frozenset(key for keys in parts.values() for key in keys)
        keys = tuple(queries.resolve(ref) for ref in params.get("refs", ()))
        if method == "workbench.show_results":
            context.check_results(params["refs"])
            return frozenset(keys)
        return keys

    def submit(self, identifier, method, params, context, check):
        queries = context.queries
        read_revision = context.analysis_revision if method == "workbench.show_results" else None
        if identifier in self._jobs:
            return self.status(identifier, queries)
        cancelled = Event()

        def guarded():
            check()
            if cancelled.is_set():
                raise WorkbenchError("CANCELLED", "工作台操作已取消。")

        def run():
            guarded()
            revision = self._port.change_view(method, params, keys, guarded, read_revision=read_revision)

            def receipt():
                state = self._port.snapshot(guarded, expected_view=revision)
                if state.get("ready") is False:
                    raise WorkbenchError("QUERY_PENDING", "工作台正在更新视图。", retryable=True)
                return state

            return read_when_ready(receipt, guarded)

        if method == "workbench.stage_results":
            self._stage(params, context)
            future = Future()
            future.set_result({})
        else:
            if sum(not job.future.done() for job in self._jobs.values()) >= 8:
                raise WorkbenchError("BUSY", "工作台操作队列已满。", retryable=True)
            keys = self._targets(method, params, context)
            future = self._executor.submit(run)
        self._jobs[identifier] = ViewJob(future, cancelled)
        return self.status(identifier, queries)
