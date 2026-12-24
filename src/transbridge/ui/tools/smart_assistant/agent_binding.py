# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One investigation window owns one session-scoped task subscription."""

from concurrent.futures import ThreadPoolExecutor
import logging
from threading import Event

from PyQt6.QtCore import QObject, QTimer, pyqtSlot

from transbridge.application.assistant_requests.agent_messages import supplement_command
from transbridge.application.assistant_requests.agent_results import agent_index, verified_material
from transbridge.application.assistant_requests.agent_routing import continue_command
from transbridge.application.assistant_requests.task_controls import AGENT_JOB_METADATA, AGENT_JOB_TYPE
from transbridge.application.contracts import JobRef
from transbridge.application.tasks import OwnerRef
from transbridge.ui.presentation.task_projection import TaskProjectionBinding

from .agent_progress_view import AgentProgress, AgentProgressView

logger = logging.getLogger(__name__)

_STATUS = {
    "queued": "排队中",
    "running": "调查中",
    "paused": "已暂停",
    "cancelling": "正在停止",
    "cancelled": "已停止",
    "completed": "已完成",
    "failed": "调查失败",
    "partial": "部分完成",
    "interrupted": "已中断",
}
_TOOLS = {
    "query_scoped_entries": "检索词条",
    "read_entries": "读取原译文",
    "lookup_terminology": "查询术语",
    "read_dialogue_context": "关联对话",
}
_PAGE = 8000


def _details(data, grant, status, charges, progress, inbox):
    lines = [status]
    if inbox.get("sources"):
        sent = len(inbox["deliveries"])
        missed = len(inbox.get("undelivered", {}))
        pending = len(inbox["sources"]) - sent - missed
        lines.append(f"补充材料 · 已送达 {sent} 条 · 等待 {pending} 条 · 未送达 {missed} 条")
    if "rounds" in progress and "queries" in progress:
        lines.append(f"已完成 {progress['rounds']} 轮 · 已查询 {progress['queries']} 次")
    coverage = data.get("coverage") or progress
    if coverage.get("total") and all(key in coverage for key in ("complete", "partial", "unread")):
        lines.append(
            f"共 {coverage['total']} 条 · 完整读取 {coverage['complete']} 条 · "
            f"部分读取 {coverage['partial']} 条 · 未读 {coverage['unread']} 条"
        )
    elif coverage.get("reason"):
        lines.append(coverage["reason"])
    lines.append("授权查询 · " + "、".join(_TOOLS.get(name, name) for name in grant.tools))
    if grant.skills:
        lines.append("技能 · " + "、".join(grant.skills))
    if charges:
        tokens = sum(row["charged_tokens"] for row in charges)
        durations = [row["duration_ms"] for row in charges if "duration_ms" in row]
        elapsed = f"模型耗时 {sum(durations) / 1000:g} 秒" if len(durations) == len(charges) else "模型耗时待回报"
        models = "、".join(dict.fromkeys(row["model"] for row in charges))
        source = "含预留或估算" if any(row["source"] != "reported" for row in charges) else "实报"
        lines.append(f"{models} · {len(charges)} 次尝试 · {tokens} Token（{source}）· {elapsed}")
    lines.extend(data.get("gaps", ()))
    return "\n".join(lines)


def _read_rows(service, context, request_id, revision, subscription):
    state = service.state(context)
    request = next((r for r in service.requests(state) if r.request_id == request_id), None)
    if (
        not request
        or request.revision != revision
        or request.session_id != context.session_id
        or state.get("session_tombstone")
        or any(context.to_dict().get(key) != value for key, value in request.scope)
    ):
        return ()
    dispatches = {d.run_id: d for d in request.dispatches if d.delegation}
    runtime = getattr(service, "agent_runtime", None)
    active = bool(runtime and runtime.enabled and not request.terminal)
    activities = {(a.job_id, a.run_id): a for a in subscription.states() if a.job_type == AGENT_JOB_TYPE}
    usage = {}
    for row in state.get("agent_usage", {}).values():
        if row["request_id"] == request_id and row["revision"] == revision and row["status"] != "unsent":
            usage.setdefault((row["dispatch_id"], row["run_id"]), []).append(row)
    rows = []
    for data in agent_index(request, state):
        run_id = data["run_id"]
        dispatch = dispatches[run_id]
        grant = dispatch.delegation
        activity = activities.get((dispatch.job_id, run_id))
        actions = []
        status = _STATUS.get(dispatch.status, "状态待核对")
        command = ""
        if dispatch.status == "running":
            status = "等待任务状态"
            if activity:
                status = "正在保存结果" if activity.is_terminal else _STATUS.get(activity.state, "状态待核对")
                if activity.available_actions.cancel:
                    actions.append("cancel")
                if request.status == "open" and not request.pause_reasons and grant.lease_epoch == request.lease_epoch:
                    actions.extend(a for a in ("pause", "resume") if getattr(activity.available_actions, a))
                    if (
                        active
                        and getattr(runtime, "messaging_enabled", False)
                        and activity.state in {"queued", "running", "paused"}
                    ):
                        command = supplement_command(run_id)
        elif grant.result_ref:
            actions.append("read")
            if (
                active
                and getattr(runtime, "resume_enabled", False)
                and dispatch.status in {"partial", "completed"}
                and data.get("count")
            ):
                command = continue_command(run_id)
        rows.append(
            AgentProgress(
                run_id,
                dispatch.job_id,
                dispatch.dispatch_id,
                grant.goal,
                _details(
                    data,
                    grant,
                    status,
                    usage.get((dispatch.dispatch_id, run_id), ()),
                    dict(activity.progress) if activity else {},
                    state.get("agent_messages", {}).get(run_id, {}),
                ),
                tuple(actions),
                command=command,
                revision=activity.revision if activity else -1,
                version=dispatch.last_sequence,
            )
        )
    return tuple(rows)


def _page(service, context, request_id, row, page):
    data = verified_material(service, context, request_id, row.run_id, row.version)
    lines = []
    for index, finding in enumerate(data["findings"], 1):
        lines.append(f"{index}. {finding['reason']}")
        if finding.get("suggestion"):
            lines.append("建议 · " + finding["suggestion"])
        for evidence in finding["evidence"]:
            for key, title in (
                ("entry_key", "词条"),
                ("original", "原文"),
                ("translation", "译文"),
                ("context", "上下文"),
            ):
                if key in evidence:
                    lines.append(f"{title} · {evidence[key]}")
        lines.append("")
    lines.extend(data.get("gaps", ()))
    text = "\n".join(lines)
    end = (page + 1) * _PAGE
    return text[page * _PAGE : end], end < len(text)


def _control(projection, actor, request_id, revision, row, action, closed):
    ref = JobRef(row.job_id, actor.owner_id, row.run_id)
    snapshot = projection.get(ref, actor)
    metadata = dict(snapshot.specification.metadata)
    if (
        not actor.same_scope(snapshot.owner)
        or snapshot.specification.job_type != AGENT_JOB_TYPE
        or metadata.get(AGENT_JOB_METADATA) != "true"
        or metadata.get("assistant_request_id") != request_id
        or metadata.get("assistant_request_revision") != str(revision)
        or metadata.get("assistant_dispatch_id") != row.dispatch_id
        or snapshot.revision != row.revision
    ):
        raise ValueError("调查归属或状态已变化")
    if not closed.is_set():
        result = projection.control(ref, actor, action, expected_revision=row.revision)
        if not result.accepted:
            raise ValueError(result.code)


class AgentBinding(QObject):
    """Coalesce bursts and collect completed background work only on the GUI thread."""

    def __init__(self, view: AgentProgressView, *, service, context, request, runtime, projection, current):
        super().__init__(view)
        self.view = view
        self._service = service
        self._context = context
        self.request_id = request.request_id
        self.revision = request.revision
        self._current = current
        self._projection = projection
        self._actor = OwnerRef(
            context.owner_id, "smart-assistant", context.project_id, context.variant_id, context.session_id
        )
        self._closed = Event()
        self._dirty = Event()
        dirty = self._dirty
        self._subscription = TaskProjectionBinding(
            runtime, self._actor, lambda state: dirty.set() if state.job_type == AGENT_JOB_TYPE else None
        )
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="investigation-view")
        # Parent destruction may skip finished() and release Python attributes
        # before Qt sends destroyed(). Cleanup must not dereference either widget.
        closed, subscription, pool = self._closed, self._subscription, self._pool

        def shutdown():
            if not closed.is_set():
                closed.set()
                subscription.close()
                pool.shutdown(wait=False, cancel_futures=True)

        self._shutdown = shutdown
        view.destroyed.connect(shutdown)
        self._loading = self._pool.submit(self._start)
        self._reading = None
        self._controls = {}
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(80)
        view.action.connect(self._act)
        view.finished.connect(self.close)

    def _start(self):
        self._subscription.start()
        return self._load()

    def _load(self):
        return _read_rows(self._service, self._context, self.request_id, self.revision, self._subscription)

    def refresh(self):
        self._dirty.set()

    def _act(self, row, action, page):
        if self._closed.is_set() or not self._current():
            return
        visible = self.view.rows.get(row.run_id)
        if visible is None or visible.data != row or action not in row.actions:
            return
        if action == "read":
            if self._reading:
                self._reading[0].cancel()
            self.view.clear_material()
            self.view.status.setText("正在核验调查依据……")
            future = self._pool.submit(_page, self._service, self._context, self.request_id, row, page)
            self._reading = future, row, page
        elif row.run_id not in self._controls:
            self._controls[row.run_id] = self._pool.submit(
                _control, self._projection, self._actor, self.request_id, self.revision, row, action, self._closed
            )

    def _tick(self):
        if self._closed.is_set():
            return
        if not self._current():
            self.view.close()
            return
        if self._loading and self._loading.done():
            loaded, self._loading = self._loading, None
            try:
                self.view.display(loaded.result())
            except Exception:
                logger.exception("Could not read investigation status")
                self.view.display(())
                self.view.status.setText("无法读取调查进度，请重新打开。")
        if self._reading and self._reading[0].done():
            (future, row, page), self._reading = self._reading, None
            try:
                text, more = future.result()
                visible = self.view.rows.get(row.run_id)
                if visible and visible.data == row:
                    self.view.display_page(row, page, text, more)
                    self.view.status.setText("调查依据只读，查看不会修改词条。")
            except Exception:
                logger.warning("Could not verify investigation material", exc_info=True)
                self.view.status.setText("无法核验调查依据，请检查权限和版本。")
        for run_id, future in tuple(self._controls.items()):
            if future.done():
                del self._controls[run_id]
                try:
                    future.result()
                    self.refresh()
                except Exception:
                    logger.warning("Investigation control rejected", exc_info=True)
                    self.view.status.setText("调查状态已变化或操作失败，请核对任务中心。")
        if self._dirty.is_set() and self._loading is None:
            self._dirty.clear()
            self._loading = self._pool.submit(self._load)

    @pyqtSlot()
    def close(self):
        if self._closed.is_set():
            return
        self._timer.stop()
        self._shutdown()
