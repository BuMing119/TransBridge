# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Expose desktop mod actions as native tools and return their actual outcomes."""

from functools import partial
import logging
import re
import time

from transbridge.application.assistant_requests.models import RequestError
from transbridge.application.mod_tasks.catalog import actions
from transbridge.application.mod_tasks.types import Action, TaskError

from ..tool_registry import ToolRegistry, ToolSpec
from .mod_task_paths import authorize_task_paths
from .types import ExecutionContext, ToolResult

_logger = logging.getLogger(__name__)
_TITLES = {
    "fomod.analyze": "分析 FOMOD 安装包",
    "fomod.translate": "生成或更新 FOMOD 汉化包",
    "fomod.review": "查看 FOMOD 译文与文件",
    "fomod.resume": "继续处理 FOMOD 汉化包",
    "nexus.check": "联网检查 Nexus Mods 更新",
    "nexus.team": "查看我管理的 Nexus Mods",
    "nexus.lookup": "查看 Nexus Mods 文件和版本",
    "nexus.download": "下载原版文件",
    "nexus.bindings": "查看工程关联",
    "nexus.bind": "保存工程关联",
    "nexus.unbind": "解除工程关联",
    "nexus.adapt": "登记已适配的原版版本",
    "nexus.preview_migration": "预览原版更新",
    "nexus.migrate": "备份并更新所有翻译版本",
    "nexus.migration_status": "核对当前工程的原版迁移结果",
    "nexus.preview_package": "预览汉化包文件",
    "nexus.package": "生成本地汉化包",
    "nexus.preview_release": "预览 Nexus Mods 发布内容",
    "nexus.publish": "公开发布到 Nexus Mods",
    "nexus.releases": "查询 Nexus Mods 发布记录",
    "nexus.verify_release": "联网核实 Nexus Mods 发布结果",
    "tasks.status": "查看本次对话的模组任务",
    "tasks.cancel": "取消本次对话的模组任务",
}
_ID = {"id": {"type": "string", "minLength": 1, "description": "Task ID returned in this conversation."}}
_CONTROLS = {
    "tasks.status": Action("Read the progress and result of a FOMOD or Nexus Mods task.", _ID, ("id",), write=False),
    "tasks.cancel": Action(
        "Request cancellation of a FOMOD or Nexus Mods task. Completed operations cannot be undone.", _ID, ("id",)
    ),
}


def _name(action):
    if action == "nexus.status":
        return "get_nexus_status"
    return action.replace("tasks.", "mod_task_").replace(".", "_")


def _native_help(text: str) -> str:
    return re.sub(r"(?:nexus|fomod)\.[a-z_]+", lambda m: _name(m.group()), text)


def _native_schema(value):
    if not isinstance(value, dict):
        return value
    return {
        key: _native_help(item) if key == "description" and isinstance(item, str) else _native_schema(item)
        for key, item in value.items()
    }


def _publication(task, result):
    status = result.get("status")
    if result.get("duplicate"):
        return ToolResult.fail("发现已有发布记录，本次未重复上传。", data=task, error_code="RELEASE_CONFLICT")
    if status == "done" and result.get("published"):
        return ToolResult.ok("已发布到 Nexus Mods。", task)
    if status == "unknown":
        return ToolResult.fail(
            "发布结果待核实，请用 nexus_verify_release 查询这条发布记录，勿重新上传。",
            data=task,
            error_code="NEXUS_RELEASE_UNVERIFIED",
        )
    if result.get("published") or status == "partial":
        return ToolResult.partial_ok("文件已发布，附加操作尚未完成，请核对发布记录，勿重新上传。", task)
    if status == "cancelled":
        return ToolResult.fail("发布已取消。", data=task, error_code="TASK_CANCELLED", error_category="cancelled")
    return ToolResult.fail("发布未完成，请核对发布记录和失败原因。", data=task, error_code="NEXUS_RELEASE_FAILED")


def _outcome(action, task):
    status = task["status"]
    if action == "tasks.status":
        return ToolResult.ok("已查询任务状态。", task)
    if action == "tasks.cancel":
        return ToolResult.ok("已请求取消，请以实际任务状态为准。" if status == "running" else "任务已结束。", task)
    if status == "completed":
        result = task.get("result") or {}
        if result.get("status") == "scope_changed":
            return ToolResult.fail(
                "原对话的操作已结束，请切回原工程或账号核实，勿自动重做。",
                data=task,
                error_code="TASK_SCOPE_CHANGED",
            )
        if action == "nexus.publish":
            return _publication(task, result)
        if action in {"fomod.translate", "fomod.resume"} and result.get("status") != "published":
            return ToolResult.partial_ok("尚未生成汉化包，请用 fomod_review 查看需要处理的条目。", task)
        return ToolResult.ok(f"已完成{_TITLES[action]}。", task)
    if status == "cancelled":
        return ToolResult.fail("任务已取消。", data=task, error_category="cancelled", error_code="TASK_CANCELLED")
    error = task.get("error") or {}
    return ToolResult.fail(
        error.get("message") or "任务未完成。", data=task, error_code=error.get("code") or "TASK_FAILED"
    )


def _execute(action: str, args: dict, ctx: ExecutionContext) -> ToolResult:
    service = getattr(ctx.app_context, "mod_tasks", None)
    if service is None:
        return ToolResult.fail("请从桌面工作台执行模组任务。", error_code="RUNTIME_CONTEXT_REQUIRED")
    spec = ToolRegistry.get(_name(action))
    pending = False
    try:
        params = authorize_task_paths(spec, args, ctx) if spec.input_paths or spec.output_paths else args
        task = service.assistant(ctx, action, params)
        if action in _CONTROLS:
            return _outcome(action, task)
        # Stay in the ReAct or plan worker until settlement. Returning at submission
        # would release the request's write lease before the actual commit.
        token = getattr(ctx, "cancellation_token", None)
        stopping = False
        while task["status"] == "running":
            pending = True
            if not stopping and token is not None and token.is_cancelled:
                stopping = True
                task = service.follow(ctx, task["id"], cancel=True)
                continue
            time.sleep(0.1)
            task = service.follow(ctx, task["id"])
        return _outcome(action, task)
    except (RequestError, TaskError) as exc:
        if not pending or spec.permission == "read":
            return ToolResult.fail(str(exc), error_code=exc.code)
    except Exception as exc:
        _logger.warning("Cannot execute %s (%s)", action, type(exc).__name__)
        if spec.permission == "read":
            return ToolResult.fail("无法获取模组任务结果，请检查工作台。", error_code="MOD_TASK_FAILED")
    return ToolResult.fail("未能核实操作结果，请先检查记录，避免重复执行。", error_code="OUTCOME_UNKNOWN")


def _register():
    for action, contract in (actions() | _CONTROLS).items():
        if action not in _TITLES:
            continue
        description = _native_help(contract.description)
        ToolRegistry.register(
            ToolSpec(
                name=_name(action),
                display_name=_TITLES[action],
                description=f"①{description} ②Pass the returned id to dependent tools. Inspect result for the outcome.",
                parameters=_native_schema(contract.schema()),
                execute=partial(_execute, action),
                permission="write" if contract.write else "read",
                request_scope="selection" if contract.write else "target",
                require_confirmation=bool(
                    contract.outputs
                    or any(key in contract.required for key in contract.inputs)
                    or action in {"nexus.publish", "nexus.migrate"}
                ),
                is_long_running=action not in _CONTROLS,
                desktop_only=True,
                input_paths=contract.inputs,
                output_paths=contract.outputs,
            ),
            namespace="mod_tasks" if action in _CONTROLS else action.split(".")[0],
        )


_register()
