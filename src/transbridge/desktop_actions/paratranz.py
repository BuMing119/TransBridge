# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""ParaTranz project queries, local binding commands and confirmed export jobs."""

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from transbridge.application.contracts import OperationOutcome
from transbridge.application.io.publish import FileFingerprint, ImmediateCommitGuard, OsPublishFilesystem
from transbridge.application.mod_tasks.paths import absolute_path
from transbridge.application.mod_tasks.types import Action, Result, TaskError
from transbridge.application.ports.paratranz import (
    ExportJobFailed,
    ExternalServiceCategory,
    ExternalServiceError,
    ParaTranzExportJob,
)
from transbridge.application.projects.remote_binding import ResolvedParaTranzTarget
from transbridge.application.sync import ArtifactPublishRequest, ParaTranzArtifactPublisher
from transbridge.application.tasks import TaskCancelled
from transbridge.paratranz.management_queries import (
    HISTORY_LAST_PAGE,
    ProjectRequired,
    TargetError,
    binding_summary,
    operation_target,
    project_summary,
)
from transbridge.paratranz.project_binding import BindingContextError, BindingSelection
from transbridge.paratranz.project_catalog import ParaTranzProjectCatalog
from transbridge.paratranz.service import ParaTranzService

from .paratranz_account import account_stamp
from .paratranz_diagnostics import UNBOUND, remote_reason
from .paths import file_request

_NUMBER = {"type": "integer", "minimum": 1}
_PROJECT = {"project_id": _NUMBER}
_REVISION_FIELDS = ("id", "status", "name", "filename", "createdAt", "type", "uid", "insert", "update", "remove")
_ARTIFACT_FIELDS = ("id", "artifactId", "revision", "createdAt", "total", "translated", "reviewed", "duration")

ACTIONS = {
    "paratranz.projects": Action(
        'List projects. Use uid="my" for memberships (default), or "" to browse all visible projects.',
        {
            "uid": {"type": "string", "enum": ["my", ""]},
            "offset": {"type": "integer", "minimum": 0},
            "limit": {**_NUMBER, "maximum": 200},
        },
        write=False,
    ),
    "paratranz.project": Action(
        "Read project details. Omit project_id to use the current local binding.", _PROJECT, write=False
    ),
    "paratranz.binding": Action(
        "Read the local project's ParaTranz binding and availability offline.", {}, write=False
    ),
    "paratranz.bind": Action(
        "Bind the current local project to a project of the signed-in user on explicit request.",
        _PROJECT,
        ("project_id",),
    ),
    "paratranz.unbind": Action(
        "Clear only the specified local binding on explicit request. This leaves the remote project unchanged.",
        _PROJECT,
        ("project_id",),
    ),
    "paratranz.history": Action(
        "Read one upload history page (50 revisions, starting at page 1). Defaults to the current binding.",
        {**_PROJECT, "page": {**_NUMBER, "maximum": HISTORY_LAST_PAGE}},
        write=False,
    ),
    "paratranz.preview_export": Action(
        "Preview a new server export (trigger) or save the existing ZIP (download). "
        "Download requires an absolute output_path. Set overwrite only on explicit request. "
        "Show the target and wait for confirmation before paratranz.export.",
        {
            **_PROJECT,
            "mode": {"type": "string", "enum": ["trigger", "download"]},
            "output_path": {"type": "string", "minLength": 1},
            "overwrite": {"type": "boolean"},
        },
        ("mode",),
        write=False,
        outputs=("output_path",),
    ),
    "paratranz.export": Action(
        "Execute the confirmed export preview once. If pending, check export_status without resubmitting.",
        {"preview_task_id": {"type": "string", "minLength": 1}, "confirmed": {"type": "boolean", "const": True}},
        ("preview_task_id", "confirmed"),
    ),
    "paratranz.export_status": Action(
        "Check a submitted export by export_task_id alone, preserving its original account and target. "
        "Alternatively use a ParaTranz job_id with optional project_id. Never starts an export or download.",
        {**_PROJECT, "job_id": _NUMBER, "export_task_id": {"type": "string", "minLength": 1}},
        write=False,
    ),
}


def _public_fields(record, fields):
    """Keep arbitrary response data, including signed download URLs, outside the SDK."""
    return {key: record[key] for key in fields if key in record and type(record[key]) in (str, int, float, bool)}


def _bind(run, project_id, token):
    selection = run.ui(BindingSelection.capture)
    if not selection.catalog_key.account_user_id:
        raise TaskError("ACCOUNT_REQUIRED", "绑定项目需要已验证的 ParaTranz 账号。")
    project = selection.member_project(ParaTranzProjectCatalog(), project_id, cancellation=token)
    if project is None:
        raise TaskError("NOT_MEMBER", "当前 ParaTranz 账号不是所选项目的成员。")

    def commit(app):
        run.require_editable()
        return selection.bind(app, project)

    outcome = run.ui(commit)
    if not outcome.is_success:
        raise TaskError("BINDING_FAILED", "ParaTranz 项目绑定保存失败。")
    return Result(project_summary(project))


def _unbind(run, project_id):
    def commit(app):
        run.require_editable()
        if binding_summary(app).get("id") != project_id:
            raise TaskError("BINDING_CHANGED", "当前绑定与指定项目不符，未解除绑定。")
        return app.clear_paratranz_binding()

    outcome = run.ui(commit)
    if not outcome.is_success:
        raise TaskError("BINDING_FAILED", "ParaTranz 项目绑定解除失败。")
    return Result({"unbound": project_id})


def _query(client, action, params, project_id, token):
    if action == "paratranz.projects":
        projects = client.list_projects(uid=params.get("uid", "my") or None, cancellation=token)
        start = params.get("offset", 0)
        end = start + params.get("limit", 50)
        return Result({
            "projects": [project_summary(project) for project in projects[start:end]],
            "total": len(projects),
            "next_offset": end if end < len(projects) else None,
        })
    if action == "paratranz.project":
        return Result(project_summary(client.get_project(project_id, cancellation=token), details=True))
    if action == "paratranz.history":
        page = params.get("page", 1)
        history = client.list_upload_history(project_id, page=page, cancellation=token)
        return Result({
            "project_id": project_id,
            "page": page,
            "history": [_public_fields(row.raw, _REVISION_FIELDS) for row in history],
        })
    if action == "paratranz.export_status":
        job_id = params["job_id"]
        record = client.get_job(project_id, job_id, cancellation=token)
        job = ParaTranzExportJob.from_mapping(record, expected_id=job_id)
        return Result({"project_id": project_id, "job_id": job_id, "status": job.status.name.lower()})
    raise TaskError("INVALID_ARGUMENT", "未知的 ParaTranz 查询。")


@dataclass(frozen=True, slots=True)
class _Connection:
    account: tuple
    target: ResolvedParaTranzTarget | None
    explicit_id: int | None

    @classmethod
    def capture(cls, app, params, *, browse=False):
        return cls(account_stamp(app), None if browse else operation_target(app, params), params.get("project_id"))

    def verify(self, app):
        if account_stamp(app) != self.account:
            raise TaskError("ACCOUNT_CHANGED", "ParaTranz 账号或连接配置已变化。")
        args = {} if self.explicit_id is None else {"project_id": self.explicit_id}
        if self.target and operation_target(app, args) != self.target:
            raise TaskError("BINDING_CHANGED", "ParaTranz 工程绑定已变化。")

    def snapshot(self, app):
        self.verify(app)
        snapshot = app.config.copy_for_execution()
        snapshot.user_id = self.account[0].account_user_id
        return snapshot


@dataclass(frozen=True, slots=True)
class _Export:
    connection: _Connection
    output: Path | None
    previous: FileFingerprint | None


def _preview(run, params):
    connection = run.ui(lambda app: _Connection.capture(app, params))
    target = connection.target
    if not connection.account[0].account_user_id:
        raise TaskError("ACCOUNT_REQUIRED", "导出需要已验证的 ParaTranz 账号。")
    output = previous = None
    if params["mode"] == "download":
        if "output_path" not in params:
            raise TaskError("OUTPUT_REQUIRED", "缺少导出包的本机 ZIP 保存路径。")
        output = absolute_path(params["output_path"])
        file_request(run.request, output.parent)
        if output.suffix.lower() != ".zip" or (output.exists() and not output.is_file()):
            raise TaskError("OUTPUT_INVALID", "导出目标必须是普通 ZIP 文件。")
        if params.get("overwrite", False):
            # Use the publisher's content comparison even if an edit kept the original ZIP size and timestamp.
            previous = OsPublishFilesystem().fingerprint(str(output))
        elif output.exists():
            raise TaskError("OUTPUT_EXISTS", "输出文件已存在，覆盖需要用户明确授权。")
        else:
            previous = FileFingerprint.missing()
    elif "output_path" in params or "overwrite" in params:
        raise TaskError("INVALID_ARGUMENT", "触发远端导出不接受本地路径或覆盖选项。")
    plan = _Export(connection, output, previous)
    return Result(
        {
            "project_id": target.project_id,
            "project_name": target.project_name,
            "account_user_id": connection.account[0].account_user_id,
            "mode": params["mode"],
            "output_path": str(output) if output else None,
            "overwrite": bool(previous and previous.exists),
        },
        private=plan,
    )


def _export(run, params, token):
    if params.get("confirmed") is not True:
        raise TaskError("CONFIRMATION_REQUIRED", "本次导出预览尚未获得用户确认。")
    plan = run.consume(params["preview_task_id"], "paratranz.preview_export").private
    if plan.output:
        absolute_path(plan.output)
        file_request(run.request, plan.output.parent)
    with closing(ParaTranzService.from_config(run.ui(plan.connection.snapshot))) as client:
        publisher = ParaTranzArtifactPublisher(client)
        if plan.output:
            return _download(run, publisher, plan, token)
        return _trigger(run, publisher, plan.connection, token)


def _trigger(run, publisher, connection, token):
    project_id = connection.target.project_id
    submitting = False
    accepted = None
    data = {"project_id": project_id}

    def before_submit():
        nonlocal submitting
        run.ui(connection.verify)
        submitting = True

    def remember(job):
        nonlocal accepted
        accepted = job

    run.progress("正在提交导出并等待新的导出记录")
    try:
        artifact, job = publisher.trigger_and_wait(
            project_id,
            cancellation=token,
            poll_interval_seconds=2,
            max_poll_attempts=16,
            timeout_seconds=30,
            before_submit=before_submit,
            on_job=remember,
        )
    except (ExternalServiceError, TaskCancelled) as exc:
        # A failed GET or cancelled wait cannot undo a confirmed POST. Preserve
        # the last validated job, never the raw error or a signed download URL.
        if not submitting:
            raise
        code = "CANCELLED" if isinstance(exc, TaskCancelled) else f"REMOTE_{exc.category.value.upper()}"
        if accepted is None:
            if code == "REMOTE_CANCELLED":
                code = "CANCELLED"
            reason = "导出请求已取消。" if code == "CANCELLED" else remote_reason(code)
            raise TaskError(code, reason + "未取得有效导出回执，无法确认远端是否受理。") from exc
        data["poll_error"] = code
        artifact = None
        job = {"id": accepted.job_id, "status": accepted.status.value}
    data.update(
        status="pending" if artifact is None else "ready",
        job=_public_fields(job, ("id", "status")),
        artifact=None if artifact is None else _public_fields(artifact, _ARTIFACT_FIELDS),
    )
    return Result(data, private=connection)


def _download(run, publisher, plan, token):
    def allowed():
        run.ui(plan.connection.verify)
        absolute_path(plan.output)
        return True

    run.progress("正在下载并校验现有 ZIP")
    request = ArtifactPublishRequest(
        plan.connection.target.project_id,
        str(plan.output),
        run.id,
        ImmediateCommitGuard(run.id, active=allowed),
        cancellation=token,
        expected_target=plan.previous,
    )
    outcome = publisher.publish(request, download_existing=True)
    if outcome.outcome == OperationOutcome.CANCELLED:
        raise TaskError("CANCELLED", "导出包下载已取消。")
    if outcome.outcome == OperationOutcome.FAILED:
        run.check()
        code = outcome.diagnostics[0].code
        reason = "导出包下载未完成。"
        if code.startswith("REMOTE_"):
            reason = remote_reason(code)
        elif code == "ARTIFACT_TARGET_CHANGED":
            reason = "目标文件在预览后已变化，未覆盖。"
        raise TaskError(code, reason)
    return Result({
        "status": outcome.outcome.value,
        "output_path": str(plan.output),
        "warnings": [diagnostic.code for diagnostic in outcome.diagnostics],
    })


def _read(run, action, params, token):
    browse = action == "paratranz.projects"
    if action == "paratranz.export_status" and "export_task_id" in params:
        if len(params) != 1:
            raise TaskError("INVALID_ARGUMENT", "凭导出任务查询时不能另行指定远端项目或任务。")
        receipt = run.previous(params["export_task_id"], "paratranz.export")
        if not isinstance(receipt.private, _Connection):
            raise TaskError("INVALID_ARGUMENT", "这项操作没有提交远端导出任务。")
        connection = receipt.private
        params = {"job_id": receipt.data["job"]["id"]}
    else:
        if action == "paratranz.export_status" and "job_id" not in params:
            raise TaskError("INVALID_ARGUMENT", "缺少导出任务回执或远端任务编号。")
        connection = run.ui(lambda app: _Connection.capture(app, params, browse=browse))
    config = run.ui(connection.snapshot)
    if browse and params.get("uid", "my") == "my" and not config.user_id:
        raise TaskError("ACCOUNT_REQUIRED", "查询参与的项目需要已验证的 ParaTranz 账号。")
    target = connection.target
    with closing(ParaTranzService.from_config(config)) as client:
        result = _query(client, action, params, target.project_id if target else None, token)
    run.ui(connection.verify)
    return result


def execute(run, action: str, params: dict) -> Result:
    try:
        if action == "paratranz.binding":
            return Result(run.ui(binding_summary))
        if action == "paratranz.unbind":
            return _unbind(run, params["project_id"])
        if action == "paratranz.preview_export":
            return _preview(run, params)
        token = run.cancellation_token
        if action == "paratranz.bind":
            return _bind(run, params["project_id"], token)
        if action == "paratranz.export":
            return _export(run, params, token)
        return _read(run, action, params, token)
    except BindingContextError as exc:
        raise TaskError("PARATRANZ_TARGET_INVALID", "本地工程或 ParaTranz 连接已变化或不可用。") from exc
    except ProjectRequired as exc:
        raise TaskError("PARATRANZ_TARGET_INVALID", UNBOUND) from exc
    except TargetError as exc:
        raise TaskError("PARATRANZ_TARGET_INVALID", str(exc)) from exc
    except ExportJobFailed as exc:
        raise TaskError("ARTIFACT_JOB_FAILED", str(exc)) from exc
    except TaskCancelled as exc:
        raise TaskError("CANCELLED", "ParaTranz 操作已取消，已提交的更改不会撤回。") from exc
    except ExternalServiceError as exc:
        if exc.category == ExternalServiceCategory.CANCELLED:
            raise TaskError("CANCELLED", "ParaTranz 操作已取消，已提交的更改不会撤回。") from exc
        code = f"REMOTE_{exc.category.value.upper()}"
        raise TaskError(code, remote_reason(code)) from exc
    except (OSError, ValueError) as exc:
        raise TaskError("PARATRANZ_FAILED", "ParaTranz 操作失败，配置、项目或文件路径不可用。") from exc
