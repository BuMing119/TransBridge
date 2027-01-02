# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Non-interactive local project commands using the same Qt installations as the start center."""

import logging

from transbridge.application.contracts import DomainError, ErrorCategory, OperationResult
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.projects import ProjectProvisioningRequest
from transbridge.persistence.v2 import ProjectId

from .project_creation_operation import ProjectCreationOperation

_LOG = logging.getLogger(__name__)
_DIVERGED = "工作台有尚未提交到当前工程版本的修改。"
_DIRTY = "当前工程有未保存的修改，未执行切换。"
_DUPLICATE = "本地已有同名工程。"
_DIAGNOSTICS = {
    "ACTIVE_SAVE_IN_PROGRESS": "当前工程正在保存。",
    "ACTIVE_SAVE_REQUIRED": _DIRTY,
    "DIRTY_DECISION_REQUIRED": _DIRTY,
    "PROJECTION_AUTHORITY_DIVERGED": _DIVERGED,
    "PROJECT_NAME_EXISTS": _DUPLICATE,
    "PROJECT_NAME_ALREADY_EXISTS": _DUPLICATE,
    "PROJECT_NAME_CONFLICT": _DUPLICATE,
    "PROJECT_CATALOG_WRITER_BUSY": "本地工程目录正在更新。",
    "PROJECT_NOT_FOUND": "本地目录中没有唯一可用的目标工程。",
    "PROJECT_RECORD_UNAVAILABLE": "找不到工程记录。",
    "PROJECT_FORMAT_UNSUPPORTED": "无法读取当前工程格式。",
    "PROJECT_CHANGED": "工程或版本与请求的目标不一致。",
    "PROJECT_SOURCE_RECOVERY_AVAILABLE": "当前工程需要恢复，尚未作为可编辑工程打开。",
    "VARIANT_NOT_FOUND": "当前工程中没有指定的翻译版本。",
    "PERMISSION_DENIED": "没有访问工程文件的权限。",
    "RESOURCE_NOT_FOUND": "找不到所需的工程文件。",
    "CANCELLED": "操作已取消。",
    "OPERATION_CANCELLED": "操作已取消。",
}


def navigation_failure(code, fallback):
    """Keep desktop recovery instructions and raw diagnostic text out of SDK results."""
    return _DIAGNOSTICS.get(code, fallback)


def activation_guard(check):
    """Translate a revoked window request at the lifecycle's last reversible boundary."""
    try:
        check()
    except TaskError as exc:
        raise DomainError(ErrorCategory.CANCELLED, exc.code, exc.message, cause=exc) from exc


def prepare_local_project(opener, catalog, request, check, diverged):
    """Resolve the saved active version or a specific variant, entirely on the opening worker."""
    try:
        activation_guard(check)
        if diverged():
            raise DomainError(ErrorCategory.CONFLICT, "PROJECTION_AUTHORITY_DIVERGED", _DIVERGED)
        if request.variant_id is None and catalog is not None:
            matches = [p for p in catalog.list_projects().projects if p.project_id == request.project_id]
            if len(matches) != 1 or not matches[0].available:
                raise DomainError(ErrorCategory.INPUT, "PROJECT_NOT_FOUND", _DIAGNOSTICS["PROJECT_NOT_FOUND"])
        result = opener.prepare_identity(request.project_id, request.variant_id, request, paged=True)
        activation_guard(check)
        if result.is_success and result.value is not None:
            prepared = result.value
            if prepared.project_ref.identity.value != request.project_id or (
                request.variant_id is not None and prepared.variant_ref.identity.value != request.variant_id
            ):
                raise DomainError(ErrorCategory.CONFLICT, "PROJECT_CHANGED", _DIAGNOSTICS["PROJECT_CHANGED"])
        return result
    except DomainError as exc:
        return OperationResult.failed(exc, run_id=request.run_id)


def show_installed(host, identity, done, fail):
    if host.close_pending:
        fail("BINDING_EXPIRED", "窗口正在关闭，无法确认工程切换结果。")
    elif host.context.project_view_failed or host.context.active_version_identity != identity:
        fail("PROJECT_CHANGED", "工程切换后工作台未显示目标版本。")
    else:
        try:
            host.show_workbench()
        except Exception:
            _LOG.exception("Cannot show the installed project")
            fail("PROJECT_VIEW_INSTALL_FAILED", "工程版本已切换，但工作台无法显示。")
            return
        done()


def admit_navigation(host, check, fail, *, switch_to_variant=None):
    try:
        check()
    except TaskError as exc:
        fail(exc.code, exc.message)
        return False
    if host.close_pending or host.runtime_context is None or host.project_commands is None:
        fail("UNAVAILABLE", "当前窗口无法操作本地工程。")
        return False
    # An already active variant needs no save or reload.
    if host.context.dirty and (switch_to_variant is None or switch_to_variant != host.context.active_variant_id):
        fail("DIRTY_PROJECT", _DIRTY)
        return False
    return True


def open_project(host, *, project_id, check, done, fail):
    if not admit_navigation(host, check, fail):
        return
    try:
        ProjectId(project_id)
    except ValueError:
        fail("INVALID_ARGUMENT", "工程标识格式无效。")
        return
    if not getattr(host.current_project_opener, "supports_paged_workbench", False):
        fail("UNAVAILABLE", "当前窗口无法打开本地工程。")
        return

    def installed(opened):
        show_installed(host, (project_id, opened["variant_id"]), done, fail)

    if not host.project_coordinator.open_workbench_project(
        project_id, None, check=check, on_success=installed, on_failure=fail
    ):
        fail("BUSY", "工作台正忙，未开始打开工程。")


def _provision(commands, context, request, check):
    """Keep preparation, grant recheck and commit in one foreground worker."""
    try:
        activation_guard(check)
        prepared = commands.prepare_create(request, context)
        if not prepared.is_success or prepared.value is None:
            return prepared
        token = prepared.value["token"]
        try:
            activation_guard(check)
        except DomainError:
            discarded = commands.discard_create(token, context)
            if not discarded.is_success:
                _LOG.warning("Could not release cancelled project preview (%s)", discarded.outcome)
            raise
        return commands.commit_create(token, context, request_fingerprint=request.request_fingerprint)
    except DomainError as exc:
        return OperationResult.failed(exc, run_id=context.run_id)


def create_project(host, *, name, variant_name, check, done, fail):
    if not admit_navigation(host, check, fail):
        return
    if not name.strip().isprintable() or not variant_name.strip().isprintable():
        fail("INVALID_ARGUMENT", "工程名称或翻译版本名称包含不可显示的字符。")
        return
    try:
        request = ProjectProvisioningRequest(project_name=name, default_variant_name=variant_name)
    except ValueError:
        fail("INVALID_ARGUMENT", "工程和翻译版本名称须为 1 至 80 个字符，不能包含换行符或制表符。")
        return
    commands, context = host.project_commands, host.runtime_context

    def installed(result):
        if not result.is_success or result.value is None:
            code = result.diagnostics[0].code if result.diagnostics else "PROJECT_CREATE_FAILED"
            if code == "PROJECT_VIEW_INSTALL_FAILED":
                fail(code, "工程已创建，但工作台无法显示。")
            else:
                fail(code, navigation_failure(code, "无法新建工程。"))
            return
        show_installed(host, (result.value["project_id"], result.value["variant_id"]), done, fail)

    started = ProjectCreationOperation(host).start(
        lambda: _provision(commands, context, request, check),
        "正在创建本地翻译工程…",
        installed,
        lambda _error: fail("PROJECT_CREATE_FAILED", "未能确认新建工程结果。"),
        has_sources=False,
        preview_token=None,
        interactive=False,
    )
    if not started:
        fail("BUSY", "工作台正忙，未开始新建工程。")
