# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Operate the workbench's formal terminology sync service from a single external session."""

from dataclasses import dataclass, replace

from transbridge.application.contracts import JobRef
from transbridge.application.mod_tasks.types import Action, Result, TaskError
from transbridge.application.ports.paratranz import ExternalServiceError
from transbridge.application.tasks import JobState, OwnerRef, TaskAccessError, TransitionError
from transbridge.application.tasks.desktop_scope import WORKBENCH_OWNER
from transbridge.application.terminology_sync.display_text import outcome_reason
from transbridge.application.terminology_sync.draft_import_models import DraftImportStaleError
from transbridge.application.terminology_sync.execution_models import TerminologySyncItemStatus
from transbridge.application.terminology_sync.models import TerminologySyncMode
from transbridge.application.terminology_sync.planner import TerminologySyncPlanningError
from transbridge.application.terminology_sync.service import owner_from_context
from transbridge.application.terminology_sync.use_case import (
    TerminologySyncPlanAuthorizationError,
    TerminologySyncPlanStaleError,
)

from .paratranz_account import account_stamp
from .paratranz_diagnostics import remote_reason
from .term_review import CHOICES, inbound_page, inbound_preview, inbound_summary, json_value, plan_page, plan_preview

_MODE = {"type": "string", "enum": [mode.value for mode in TerminologySyncMode]}
_ID = {"type": "string", "minLength": 1}
_LIMIT = {"type": "integer", "minimum": 1, "maximum": 100}
_PAGE = {"offset": {"type": "integer", "minimum": 0}, "limit": _LIMIT}
_JOB = {"job_id": _ID, "run_id": _ID}
_CONFIRMED = {"type": "boolean", "const": True}

ACTIONS = {
    "terms.preflight": Action(
        "Check the published term version, ParaTranz account, project and mapping. No remote writes.",
        {"mode": _MODE},
        ("mode",),
        write=False,
    ),
    "terms.activate_mapping": Action(
        "Activate the reviewed mapping or change mode after explicit confirmation. "
        "If requires_replacement is true, the other translation variant will lose its mapping.",
        {"preflight_task_id": _ID, "confirmed": _CONFIRMED},
        ("preflight_task_id", "confirmed"),
    ),
    "terms.plan": Action(
        "Read ParaTranz and preview sync of published terminology. Check the target, changes and conflicts.",
        {"mode": _MODE, "limit": _LIMIT},
        ("mode",),
        write=False,
    ),
    "terms.plan_page": Action(
        "Read the next page of this plan before confirmation. Pass next_cursor as cursor.",
        {"plan_task_id": _ID, "cursor": _ID, "limit": _LIMIT},
        ("plan_task_id", "cursor"),
        write=False,
    ),
    "terms.confirm": Action(
        "Confirm a single plan only after the user explicitly approves its exact target and changes in chat.",
        {"plan_task_id": _ID, "confirmed": _CONFIRMED},
        ("plan_task_id", "confirmed"),
    ),
    "terms.execute": Action(
        "Submit the confirmed plan once. Follow job_id and run_id via terms.status until terminal.",
        {"confirmation_task_id": _ID},
        ("confirmation_task_id",),
    ),
    "terms.status": Action(
        "Read progress and paged outcomes by job_id, run_id or both. Without IDs, return the only job "
        "or a page of this launch's jobs when there is no unique match. Never resubmit to recover an ID.",
        {**_JOB, **_PAGE},
        write=False,
    ),
    "terms.retry": Action(
        "Retry only eligible failures on explicit request. Reconcile unknown outcomes first.",
        {**_JOB, "confirmed": _CONFIRMED},
        ("job_id", "run_id", "confirmed"),
    ),
    "terms.reconcile": Action(
        "Check unknown remote outcomes without repeating the writes. Poll the returned job.",
        _JOB,
        ("job_id", "run_id"),
    ),
    "terms.inbound": Action(
        "List recorded inbound change sets for the current project and variant. No terms are published.",
        _PAGE,
        write=False,
    ),
    "terms.inbound_get": Action(
        "Inspect a page of inbound changes. Use item_id to review individual items.",
        {"change_set_id": _ID, **_PAGE},
        ("change_set_id",),
        write=False,
    ),
    "terms.inbound_preview": Action(
        "Preview accept, reject or edit decisions in the local draft. Supply translation only for edit.",
        {"change_set_id": _ID, "choices": {**CHOICES, "minItems": 1}},
        ("change_set_id", "choices"),
        write=False,
    ),
    "terms.inbound_commit": Action(
        "Apply the explicitly confirmed preview to the draft only. This does not publish or change active terms.",
        {"preview_task_id": _ID, "confirmed": _CONFIRMED},
        ("preview_task_id", "confirmed"),
    ),
}


@dataclass(frozen=True, slots=True)
class _Review:
    account: object
    value: object

    def check(self, run):
        if self.account != run.ui(account_stamp):
            raise TaskError("ACCOUNT_CHANGED", "ParaTranz 账号或设置已变化，原预览失效。")


def _jobs(tasks, owner):
    return (job for job in tasks.list(owner) if job.specification.job_type.startswith("operation.terminology_sync."))


def _active(tasks, owner):
    return (job for job in _jobs(tasks, owner) if not job.is_terminal)


def revoke(grant_id, tasks, project):
    """Cancel detached sync work for this launch, including retries and reconciliation."""
    if not callable(getattr(tasks, "list", None)):
        return
    owner = OwnerRef(WORKBENCH_OWNER, WORKBENCH_OWNER, *project, session_id=grant_id)
    for job in _active(tasks, owner):
        if job.state is JobState.CANCELLING:
            continue
        try:
            tasks.cancel(job.ref, owner)
        except TransitionError as exc:
            # A concurrent completion or cancellation already stopped this job.
            if exc.code != "terminal_state" and exc.current is not JobState.CANCELLING:
                raise


def _require_idle(run, owner):
    # The window queue serializes admission for this owner. An earlier dispatch
    # can still be writing remotely on the separate task pool.
    if any(_active(run.tasks, owner)):
        raise TaskError("BUSY", "已有术语任务正在执行，本次操作未提交。")


def _reviewed(run, identifier, action, *, consume=True):
    task = run.consume(identifier, action) if consume else run.previous(identifier, action)
    task.private.check(run)
    return task.private


def _preflight(facts):
    return {
        **json_value(facts),
        "can_activate": facts.can_activate,
        "requires_replacement": facts.requires_replacement,
    }


def _activate(run, service, context, params):
    reviewed = _reviewed(run, params["preflight_task_id"], "terms.preflight").value
    token = None
    if reviewed.requires_replacement:
        token = service.issue_mapping_replacement_confirmation(context, reviewed.mode, reviewed=reviewed)
    run.require_editable()
    result = service.activate_mapping(context, reviewed.mode, token, reviewed=reviewed)
    return Result(_preflight(result))


def _confirm(run, service, owner, params):
    review = _reviewed(run, params["plan_task_id"], "terms.plan")
    summary = review.value
    if not summary.execution_available or summary.blocked or summary.has_conflicts:
        raise TaskError("PLAN_BLOCKED", "术语同步计划不可执行，存在阻断项、冲突或执行限制。")
    token = service.issue_confirmation(summary.ref, owner) if summary.requires_confirmation else None
    return Result({"confirmed": True, "ref": json_value(summary.ref)}, _Review(review.account, (summary.ref, token)))


def _submitted(ref):
    return Result({"job_id": ref.job_id, "run_id": ref.run_id})


def _job_summary(snapshot):
    return {
        "job_id": snapshot.ref.job_id,
        "run_id": snapshot.ref.run_id,
        "state": snapshot.state.value,
        "terminal": snapshot.is_terminal,
        "progress": {k: v for k, v in snapshot.progress if k in {"current", "total"} and type(v) is int},
    }


def _lookup_status(run, service, owner, params):
    if "job_id" in params and "run_id" in params:
        return _status(service, owner, JobRef(params["job_id"], owner.owner_id, params["run_id"]), params)
    jobs = [
        job
        for job in _jobs(run.tasks, owner)
        if ("job_id" not in params or job.ref.job_id == params["job_id"])
        and ("run_id" not in params or job.ref.run_id == params["run_id"])
    ]
    if len(jobs) == 1:
        return _status(service, owner, jobs[0].ref, params)
    if not jobs and ("job_id" in params or "run_id" in params):
        raise TaskError("job_not_found", "本次连接中没有匹配的术语任务。")
    start = params.get("offset", 0)
    end = start + params.get("limit", 50)
    return Result({
        "jobs": [_job_summary(job) for job in jobs[start:end]],
        "total": len(jobs),
        "next_offset": end if end < len(jobs) else None,
    })


def _outcome_reason(item):
    if item.status is TerminologySyncItemStatus.UNKNOWN:
        return "远端写入结果未知，核实前不能重试。"
    if item.status is TerminologySyncItemStatus.FAILED:
        if item.code == "ABORTED_AFTER_FATAL_REMOTE_ERROR":
            return outcome_reason(item)
        return remote_reason(item.code) if item.code.startswith("REMOTE_") else "术语同步失败。"
    return outcome_reason(item)


def _status(service, owner, ref, params):
    snapshot = service.status(ref, owner)
    data = {
        **_job_summary(snapshot),
        "can_retry": False,
        "reconcile_required": False,
        "items": [],
    }
    if not snapshot.is_terminal:
        return Result(data)
    result = service.result(ref, owner)
    if result is None:
        failure = service.failure(ref, owner)
        if failure:
            # A stored exception may contain a previous account's token, even
            # after that credential has been replaced in the live settings.
            stale = failure.code == TerminologySyncPlanStaleError.code
            data["failure"] = {
                "code": failure.code if stale else "TERMINOLOGY_SYNC_FAILED",
                "message": "同步内容已变化，原计划失效。" if stale else "术语同步未完成。",
            }
        else:
            data["result_unavailable"] = True
        return Result(data)
    start, limit = params.get("offset", 0), params.get("limit", 50)
    total = len(result.outcomes)
    page = result.outcomes[start : start + limit]
    wanted = {item.item_id for item in page}
    names = {
        item.item_id: content.original
        for item in service.result_items(ref, owner)
        if item.item_id in wanted and (content := item.local or item.remote) is not None
    }
    pending = result.retry_token
    reconcile = result.reconcile_required or bool(pending and pending.unknown_item_ids)
    data.update(
        total=total,
        next_offset=start + limit if start + limit < total else None,
        reconcile_required=reconcile,
        can_retry=pending is not None and not reconcile,
        partial=result.partial,
        items=[
            {
                "item_id": item.item_id,
                "original": names.get(item.item_id),
                "action": item.action.value,
                "status": item.status.value,
                "code": item.code,
                "remote_id": item.remote_id,
                "reason": _outcome_reason(item),
            }
            for item in page
        ],
    )
    return Result(data)


def _follow(run, service, owner, action, params):
    if action == "terms.status":
        return _lookup_status(run, service, owner, params)
    ref = JobRef(params["job_id"], owner.owner_id, params["run_id"])
    _require_idle(run, owner)
    run.require_editable()
    # Recovery credentials remain in the task service. The owner and retry evidence
    # are checked there before the executor rechecks the target and current inputs.
    retry = service.retry if action == "terms.retry" else service.reconcile
    return _submitted(retry(ref, owner, cancelled=run.cancelled))


def _commit_inbound(run, service, context, params):
    digest = _reviewed(run, params["preview_task_id"], "terms.inbound_preview").value
    # The desktop supplies the actor for this explicit review. Never accept one from a script.
    gui = run.request
    if "gui" not in gui.permissions or dict(gui.metadata).get("entrypoint") != "gui":
        raise TaskError("SCOPE_DENIED", "当前连接缺少工作台审核身份，未写入术语草稿。")
    actor = dict(gui.metadata).get("manual_actor_id", gui.owner_id)
    context = replace(context, metadata=(*context.metadata, ("manual_actor_id", actor)))
    run.require_editable()
    result = service.commit_import_ref(digest, context)
    return Result({
        "draft_ref": json_value(result.draft_ref),
        "review_status": result.review_state.status.value,
        "replayed": result.replayed,
        "reconciled": result.reconciled,
        "published": False,
    })


def _inbound(run, service, context, action, params):
    offset, limit = params.get("offset", 0), params.get("limit", 50)
    if action == "terms.inbound":
        values = service.list_inbound(context)
        return Result({
            "change_sets": [inbound_summary(item) for item in values[offset : offset + limit]],
            "total": len(values),
            "next_offset": offset + limit if offset + limit < len(values) else None,
        })
    if action == "terms.inbound_get":
        facts = service.get_inbound(context, params["change_set_id"])
        return Result(inbound_page(facts, offset, limit=limit))
    if action == "terms.inbound_preview":
        account = run.ui(account_stamp)
        data = inbound_preview(service, context, params)
        return Result(data, _Review(account, data["proposal_digest"]))
    return _commit_inbound(run, service, context, params)


def _dispatch(run, action, params, context):
    if "confirmed" in ACTIONS[action].required and params.get("confirmed") is not True:
        raise TaskError("CONFIRMATION_REQUIRED", "本次术语同步操作尚未获得用户确认。")
    if (
        not context.session_id
        or context.owner_id != WORKBENCH_OWNER
        or not context.project_id
        or not context.variant_id
    ):
        raise TaskError("SCOPE_DENIED", "当前连接没有有效的工程与翻译版本。")
    factory = run.ui(lambda app: app.terminology_sync_service_factory)
    if factory is None:
        raise TaskError("UNAVAILABLE", "当前工作台未提供术语同步服务。")
    service = factory.sync_service_for(context)
    owner = owner_from_context(replace(context, permissions=frozenset()), entrypoint=WORKBENCH_OWNER)
    run.check()
    if action == "terms.preflight":
        account = run.ui(account_stamp)
        facts = service.preflight(context, TerminologySyncMode(params["mode"]))
        return Result(_preflight(facts), _Review(account, facts))
    if action == "terms.activate_mapping":
        _require_idle(run, owner)
        return _activate(run, service, context, params)
    if action == "terms.plan":
        account = run.ui(account_stamp)
        run.progress("正在核对正式术语和 ParaTranz 术语")
        summary = service.create_plan(context, TerminologySyncMode(params["mode"]))
        data = plan_preview(service, summary, limit=params.get("limit", 50))
        data["requires_confirmation"] = True
        return Result(data, _Review(account, summary))
    if action == "terms.plan_page":
        summary = _reviewed(run, params["plan_task_id"], "terms.plan", consume=False).value
        return Result(plan_page(service, summary.ref, params["cursor"], limit=params.get("limit", 50)))
    if action == "terms.confirm":
        return _confirm(run, service, owner, params)
    if action == "terms.execute":
        _require_idle(run, owner)
        review = _reviewed(run, params["confirmation_task_id"], "terms.confirm")
        ref, token = review.value
        run.progress("正在重新核对术语、账号、版本和目标")
        authorized = service.authorize(ref, owner, token)
        review.check(run)
        run.require_editable()
        return _submitted(service.submit(authorized, owner, cancelled=run.cancelled))
    if action.startswith("terms.inbound"):
        return _inbound(run, service, context, action, params)
    return _follow(run, service, owner, action, params)


def execute(run, action: str, params: dict) -> Result:
    context = run.execution().request_context
    try:
        return _dispatch(run, action, params, context)
    except KeyError as exc:
        raise TaskError("NOT_FOUND", "计划、任务或术语审核项无效或已过期。") from exc
    except TaskAccessError as exc:
        raise TaskError(exc.code, "本次连接无权访问该术语任务，或任务不存在。") from exc
    except DraftImportStaleError as exc:
        raise TaskError(exc.code, "入站变化或术语草稿已更新，原预览失效。") from exc
    except TerminologySyncPlanningError as exc:
        raise TaskError(exc.code, "术语同步计划生成失败。") from exc
    except TerminologySyncPlanAuthorizationError as exc:
        raise TaskError(exc.code, "术语同步计划未通过授权校验。") from exc
    except TerminologySyncPlanStaleError as exc:
        raise TaskError(exc.code, "术语、翻译版本或同步目标已变化，原计划失效。") from exc
    except ExternalServiceError as exc:
        code = f"REMOTE_{exc.category.name}"
        raise TaskError(code, remote_reason(code)) from exc
    except (ValueError, OSError, RuntimeError) as exc:
        # A client may still hold the previous credential after a settings change.
        # Never pass arbitrary exception text or remote responses to the SDK.
        raise TaskError("TERMINOLOGY_SYNC_FAILED", "术语同步操作未完成。") from exc
