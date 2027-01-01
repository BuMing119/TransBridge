# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Project current checks onto an existing request card without a second task subscription."""

from dataclasses import dataclass
import logging

from transbridge.application.contracts import JobRef
from transbridge.application.tasks import OwnerRef, TaskAccessError

logger = logging.getLogger(__name__)


def checks(request):
    return tuple(d for d in request.dispatches if d.delegation and d.execution.request_revision == request.revision)


def has_suggestions(request):
    return bool(request.agent_edit_sources) or any(d.delegation.result_ref for d in checks(request))


@dataclass(frozen=True)
class CheckProgress:
    status: str
    missed: bool = False
    unconfirmed: str = ""


def saved_checks(requests, state, *, service=None, context=None):
    """Read native jobs with the session projection. Previews never observe a live job."""
    runtime = getattr(getattr(service, "agent_runtime", None), "tasks", None)
    if runtime:
        actor = OwnerRef(
            context.owner_id, "smart-assistant", context.project_id, context.variant_id, context.session_id
        )
    inbox = state.get("agent_messages", {})
    rows = {}
    for request in requests:
        for dispatch in checks(request):
            status = dispatch.status
            if runtime and status == "running":
                ref = JobRef(dispatch.job_id, actor.owner_id, dispatch.run_id)
                try:
                    snapshot = runtime.get(ref, actor)
                except TaskAccessError:
                    logger.debug("Check state unavailable during request refresh", exc_info=True)
                    status = "unknown"
                else:
                    status = snapshot.state if actor.same_scope(snapshot.owner) and snapshot.ref == ref else "unknown"
            missed = bool(inbox.get(dispatch.run_id, {}).get("undelivered"))
            action = state.get("agent_controls", {}).get(dispatch.run_id, {}).get("unconfirmed", "")
            rows[dispatch.job_id, dispatch.run_id] = CheckProgress(status, missed, action)
    return rows


_LABELS = {
    "running": "正在检查",
    "queued": "等待检查",
    "paused": "已暂停",
    "cancelling": "正在停止",
    "cancelled": "已停止",
    "completed": "已结束",
    "partial": "部分完成",
    "failed": "未完成",
    "interrupted": "已中断",
}


def check_summary(request, rows):
    groups = {}
    missed = []
    unconfirmed = []
    for dispatch in checks(request):
        row = rows.get((dispatch.job_id, dispatch.run_id), CheckProgress(dispatch.status))
        goal = dispatch.delegation.goal
        status = row.status
        if status in {"running", "queued"}:
            if request.status == "stopping":
                status = "cancelling"
            elif request.pause_reasons:
                status = "paused"
        groups.setdefault(status, []).append(goal)
        if row.missed:
            missed.append(goal)
        action = {"cancel": "停止", "pause": "暂停", "resume": "继续"}.get(row.unconfirmed)
        if action:
            unconfirmed.append(f"尚未确认“{goal}”的{action}操作是否生效，请核对任务中心。")
    active = ("running", "queued", "paused", "cancelling")
    summaries = []
    for status in dict.fromkeys((*active, *groups)):
        if status not in groups:
            continue
        goals = groups[status]
        names = "和".join(goals[:2]) + (f"等 {len(goals)} 项" if len(goals) > 2 else "")
        label = _LABELS.get(status, "状态待核对")
        if status == "running" and names.startswith("检查"):
            label = "正在"
        summaries.append(f"{label}{names}" if status in {"running", "queued"} else f"{names} · {label}")
    if missed:
        summaries.append("、".join(missed) + "未使用补充语境，如有需要请重新检查。")
    return "\n".join((*summaries, *unconfirmed))
