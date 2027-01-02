# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Workbench actions for detached, caller-owned desktop translation jobs."""

from functools import partial
from time import monotonic, sleep

from transbridge.application.mod_tasks.types import Action, Result, TaskError
from transbridge.application.security import SecretRedactor, diagnostic_exception_text
from transbridge.application.translation.task_recovery_lease import TaskRecoveryBusy

from .translation_config import START_PROPERTIES, prepare_start

_ID = {"type": "string", "minLength": 1, "maxLength": 128}
ACTIONS = {
    "translation.start": Action(
        "Launch a TransBridge translation, mixed or polish job using translation.preview arguments. "
        "Use mode=polish and strategy=strict for strict proofreading. Track the returned task_id with "
        "translation.status and inspect result_id with translation.results. Valid results are saved before "
        "automatic merge into the original source. Concurrent manual edits are preserved.",
        START_PROPERTIES,
    ),
    "translation.status": Action(
        "Check progress of one translation job by its task_id, or list this launch's jobs. "
        "Check result.merge and result.error even after completion. Include formal terminology sync jobs "
        "with include_terminology=true. Use their job_id and run_id in terms.status for details.",
        {"task_id": _ID, "include_terminology": {"type": "boolean", "default": False}},
        write=False,
    ),
    "translation.control": Action(
        "Pause, resume or stop a translation, mixed or polish job by task_id. Omit the target only for a "
        "single active root job. Use all_tasks=true without task_id only on an explicit request to control "
        "all active translation jobs in this launch and project version. Set include_terminology=true to also "
        "allow terminology sync jobs. Use their job_id as task_id. Sync jobs support stop only. "
        "Check failed_task_ids and task_states. "
        "Stopping keeps validated partial results without merging them.",
        {
            "task_id": _ID,
            "all_tasks": {"type": "boolean"},
            "include_terminology": {"type": "boolean", "default": False},
            "action": {"enum": ["pause", "resume", "stop"]},
        },
        ("action",),
    ),
    "translation.merge": Action(
        "Merge saved AI or downloaded candidates for the current source by result_id without calling a model "
        "or contacting ParaTranz. For multi-source downloads, explicitly request scope=source and check "
        "other_source_count. Confirm pending download decisions in chat before passing confirmed=true. "
        "Keep manual edits by default or defer conflicts. To replace conflicting translations and stages, "
        "review this source's candidates and current entries, then explicitly confirm prefer_incoming with "
        "confirmed=true and expected_variant_revision from the reviewed context snapshot.",
        {
            "result_id": _ID,
            "policy": {"enum": ["keep_current", "prefer_incoming", "defer"]},
            "expected_variant_revision": {"type": "integer", "minimum": 0},
            "scope": {"const": "source"},
            "confirmed": {"const": True},
        },
        ("result_id",),
    ),
}


_RECEIPT_FIELDS = ("result_id", "state", "success_count", "failed_count", "warning", "error")
_MERGE_FIELDS = (
    "applied_count",
    "unchanged_count",
    "kept_current_count",
    "pending_count",
    "receipt_saved",
    "policy",
    "application_state",
)


def _status(row, redactor):
    """Only publish business progress, never the runtime owner, launch ID or raw metadata."""
    progress = row["progress"]
    if "native_job_type" in row:
        return {
            "mode": "terminology_sync",
            "job_id": row["job_id"],
            "task_id": row["job_id"],
            "run_id": row["run_id"],
            "status": row["status"],
            "is_terminal": row["is_terminal"],
            "capabilities": row["capabilities"],
            "progress": {name: progress[name] for name in ("current", "total") if type(progress.get(name)) is int},
        }
    meta = row["metadata"]
    receipt = None
    if isinstance(result := row.get("result"), dict):
        receipt = {name: result[name] for name in _RECEIPT_FIELDS if name in result}
        if isinstance(merge := result.get("merge"), dict):
            receipt["merge"] = {name: merge[name] for name in _MERGE_FIELDS if name in merge}
    return {
        "task_id": row["task_id"],
        "result_id": meta["result_id"],
        "mode": meta["mode"],
        "source_key": meta["source_key"],
        "status": row["status"],
        "progress": {name: progress[name] for name in ("current", "total", "stage", "state") if name in progress},
        "result": redactor.redact(receipt),
        "is_terminal": row["is_terminal"],
    }


def _is_translation(row):
    owner = row.get("owner", {})
    metadata = row.get("metadata", {})
    return (
        owner.get("entrypoint") == "codex"
        and owner.get("owner_id") == "codex"
        and metadata.get("type") in {"translation", "polish"}
        and metadata.get("mode") in {"translate", "polish", "mixed"}
        and bool(metadata.get("result_id") and metadata.get("source_key"))
    )


def _track(ctx, manager, action, params, *, runtime=None):
    from transbridge.application.tasks import RuntimeTaskProjection
    from transbridge.smart_assistant.tools.task_control import control_tasks, get_scoped_task_status

    # Translations use the shared manager. Native sync jobs belong to this window's runtime.
    projection = RuntimeTaskProjection(runtime) if runtime is not None and runtime is not manager.runtime else None
    include_sync = params.get("include_terminology") is True

    def eligible(row):
        if "native_job_type" not in row:
            return _is_translation(row)
        owner = row["owner"]
        return (
            include_sync
            and owner["owner_id"] == owner["entrypoint"] == "codex"
            and all(owner.get(name) for name in ("session_id", "project_id", "variant_id"))
            and row["native_job_type"].startswith("operation.terminology_sync.")
        )

    if action == "translation.control":
        if "task_id" in params and "all_tasks" in params:
            raise TaskError("INVALID_ARGUMENT", "task_id 和 all_tasks 不能同时指定。")
        if "action" not in params or ("task_id" in params and not params["task_id"]):
            raise TaskError("INVALID_ARGUMENT", "缺少控制操作或 task_id 为空。")
        changed = control_tasks(params, ctx, manager, eligible=eligible, projection=projection)
        report_failures = (params.get("all_tasks") or include_sync) and (changed.data or {}).get("failed_task_ids")
        if not changed.success and not report_failures:
            raise TaskError(changed.error_code or "TASK_CONTROL_FAILED", changed.message)
        return Result({"failed_task_ids": [], "task_states": {}, **changed.data})

    lookup = get_scoped_task_status(params, ctx, manager, projection=projection)
    redactor = SecretRedactor(known_secrets=(ctx.request_context.session_id,), redact_paths=True)
    if "task_id" not in params:
        rows = [_status(row, redactor) for row in lookup.data["tasks"] if eligible(row)]
        return Result({"tasks": rows, "active_count": sum(not row["is_terminal"] for row in rows)})
    if not lookup.success or not eligible(lookup.data):
        raise TaskError("TASK_NOT_FOUND", "本次连接中没有符合条件的任务。")
    return Result(_status(lookup.data, redactor))


def revoke(grant_id):
    """Revoking a launch stops its own background work, including any paused jobs."""
    from transbridge.smart_assistant.tools.task_manager import TaskManager

    manager = TaskManager()
    for task_id in manager.list_active():
        row = manager.get_status(task_id)
        if _is_translation(row) and row["owner"].get("session_id") == grant_id:
            manager.cancel(task_id)


def _download_scope(ctx, record, payload, params):
    registration = ctx.captured_workbench_source
    if not registration:
        raise TaskError("SOURCE_REQUIRED", "当前没有可合入下载成果的来源。")
    if record["state"] == "pending_confirmation" and params.get("confirmed") is not True:
        raise TaskError("CONFIRMATION_REQUIRED", "合入当前来源前，用户需在对话中核对并明确确认下载成果。")
    rows = (payload or {}).get("rows", ())
    selected = [row for row in rows if row["entry_key"]["namespace"] == registration["namespace"]]
    others = len(rows) - len(selected)
    if not selected:
        raise TaskError("SOURCE_CHANGED", "下载成果中没有属于当前来源的译文。")
    if others and params.get("scope") != "source":
        raise TaskError("SOURCE_CHANGED", "下载成果涉及多个来源，仅合入当前文件需要 scope=source。")
    return {**payload, "rows": selected}, others


def _acquire_result(run, store, result_id):
    # The background worker can still be writing its final receipt. Wait only for
    # that lock, without holding the UI thread or replaying a save or a merge.
    deadline = monotonic() + 1.0
    while True:
        run.check()
        try:
            store.acquire(result_id)
            return
        except TaskRecoveryBusy as exc:
            if monotonic() >= deadline:
                raise TaskError("TASK_RESULT_BUSY", "任务仍在处理成果，本次未合入。") from exc
            sleep(0.05)


def _merge(run, ctx, params):
    from transbridge.smart_assistant.tools.translation_task_merge import merge_saved_results
    from transbridge.smart_assistant.tools.translation_task_results import locked_task_result

    result_id = params["result_id"]
    reviewed = params.get("expected_variant_revision")
    if params.get("policy") == "prefer_incoming":
        if params.get("confirmed") is not True or reviewed is None:
            raise TaskError(
                "CONFIRMATION_REQUIRED",
                "覆盖冲突需要用户核对候选译文和阶段并明确确认，"
                "同时提供 confirmed=true 和核对时的 expected_variant_revision。",
            )
    elif reviewed is not None:
        raise TaskError("INVALID_ARGUMENT", "expected_variant_revision 仅用于 prefer_incoming。")
    try:
        with locked_task_result(ctx, result_id, acquire=partial(_acquire_result, run)) as (store, record, payload):
            others = 0
            if record.get("result_kind") == "download":
                payload, others = _download_scope(ctx, record, payload, params)
            elif record.get("result_kind") or record["mode"] not in {"translate", "polish", "mixed"}:
                raise TaskError("INVALID_ARGUMENT", "仅支持合入本次连接中的翻译、润色或下载成果。")
            summary, warning = merge_saved_results(
                ctx, store, record, payload, policy=params.get("policy"), reviewed_revision=reviewed
            )
    except (OSError, ValueError, RuntimeError) as exc:
        raise TaskError("TASK_RESULT_MERGE_FAILED", diagnostic_exception_text(exc)) from exc
    return Result({"result_id": result_id, "merge": summary, "warning": warning, "other_source_count": others})


def execute(run, action, params):
    from transbridge.smart_assistant.tools.task_manager import TaskManager

    from .translation_workflow import start_translation

    if action == "translation.start":
        ctx = run.execution(detached=True)
        args, collection = prepare_start(run, params, ctx)
        started = start_translation(
            args, ctx, collection, mode=args.get("mode", "translate"), admit=run.require_editable
        )
        if not started.success:
            raise TaskError(started.error_code or "INVALID_ARGUMENT", started.message)
        return Result(started.data)
    ctx = run.execution()
    if action == "translation.merge":
        return _merge(run, ctx, params)
    if action in ("translation.control", "translation.status"):
        return _track(ctx, TaskManager(), action, params, runtime=getattr(run, "tasks", None))
    raise TaskError("INVALID_ARGUMENT", "未知翻译操作。")
