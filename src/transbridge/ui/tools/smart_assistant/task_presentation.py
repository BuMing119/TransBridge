# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read-only user-task summaries, joining background work by authoritative identities."""


def task_name(task):
    metadata = task.get("metadata", {})
    if name := metadata.get("display_name") or metadata.get("name"):
        return str(name)
    return {"translation": "翻译", "polish": "润色", "write": "写回"}.get(metadata.get("type"), "后台任务")


def related_tasks(request, tasks):
    identities = {(d.job_id, d.run_id) for d in request.dispatches if d.job_id and d.run_id}
    return tuple(
        task
        for task in tasks
        if task.get("metadata", {}).get("assistant_request_id") == request.request_id
        or (task.get("task_id"), task.get("run_id")) in identities
    )


def task_progress_text(tasks):
    lines = []
    phases = {
        "preparing": "准备中",
        "queued": "等待中",
        "cancelling": "正在取消",
        "translating": "翻译中",
        "running": "处理中",
        "saving": "保存中",
        "completed": "已完成",
        "failed": "失败",
        "cancelled": "已取消",
        "paused": "已暂停",
    }
    for task in tasks:
        progress = task.get("progress", {}) or {}
        status = task.get("status")
        phase = str(
            status
            if status in {"paused", "completed", "failed", "cancelled", "cancelling"}
            else progress.get("phase") or status or "处理中"
        )
        label = phases.get(phase, phases.get(status, "进度未知"))
        current, total = progress.get("current", 0), progress.get("total", 0)
        count = f" · {current}/{total}" if isinstance(total, (int, float)) and total > 0 else ""
        lines.append(label + count)
    return "；".join(lines)


def request_status(request):
    label = {
        "open": "待完成",
        "stopping": "正在停止",
        "completed": "已完成",
        "failed": "部分失败 / 失败",
        "cancelled": "已取消",
        "superseded": "已替换",
    }[request.status]
    waiting = {
        reason
        for item in request.items
        if item.status in {"pending", "waiting", "running"}
        for reason in item.waiting_reasons
    }
    if request.status == "open":
        if request.pause_reasons:
            label = "已暂停"
        elif waiting & {"approval", "approval_revalidation"}:
            label = "等待确认"
        elif waiting:
            label = "等待处理"
        elif any(item.status == "running" for item in request.items):
            label = "正在执行"
    if any(effect.status == "outcome_unknown" for effect in (*request.effects, *request.dispatches)):
        label = "执行结果待核对"
    return label


def task_summary(request, tasks=()):
    done = sum(item.status == "satisfied" for item in request.items)
    failed = sum(item.status == "failed" for item in request.items)
    detail = f"{request_status(request)} · 已完成 {done}/{len(request.items)} 项"
    if failed:
        detail += f" · {failed} 项失败"
    background = task_progress_text(related_tasks(request, tasks))
    return detail + (f"\n{background}" if background else "")
