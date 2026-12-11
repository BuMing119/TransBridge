# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Assistant translation controls over detached, durable AI task results."""

from __future__ import annotations

from transbridge.application.preflight.ai import AiPreflightCode, preflight_ai_run
from transbridge.application.translation.task_scope import task_entry_groups

from .base import ToolResult, require_collection, require_runtime_context
from .task_control import action_label, control_tasks, get_scoped_task_status
from .task_manager import TaskManager
from .translation_options import external_intensity, translation_config
from .translation_scope import translation_candidates
from .translation_task_run import launch_translation_task
from .translator_tool_specs import translator_tool_specs


class TranslationController:
    """Configure and control the shared task runtime and recoverable AI results."""

    def __init__(self, app_context=None, task_manager=None):
        self._ctx = app_context
        self._task_mgr = task_manager

    def start_translation(self, args: dict, ctx, collection) -> ToolResult:
        mode = args.get("mode", "translate")
        if mode not in ("translate", "polish", "mixed"):
            return ToolResult.fail(f"无效模式: {mode}，可选: translate, polish, mixed")
        if mode == "polish":
            return self.start_polish(args, ctx, collection)
        return self._start(args, ctx, collection, mode=mode)

    def start_polish(self, args: dict, ctx, collection) -> ToolResult:
        result = self._start(args, ctx, collection, mode="polish")
        if result.success and "scope" in args:
            result.data["scope"] = args["scope"]
        return result

    def _start(self, args, ctx, collection, *, mode):
        try:
            _, targets, memberships = translation_candidates(args, ctx, collection, mode=mode)
        except ValueError as exc:
            return ToolResult.fail(str(exc))
        if not targets:
            return ToolResult.fail(
                "没有可润色的词条符合本次作用域。" if mode == "polish" else "本次作用域没有可处理的词条。"
            )
        return self._launch(args, ctx, collection, targets, memberships, mode=mode)

    def _launch(self, args, ctx, collection, targets, memberships, *, mode):
        from .input_prerequisites import source_input_failure

        missing = source_input_failure(ctx, targets)
        if missing is not None:
            return missing

        try:
            config = translation_config(mode, args)
        except Exception as exc:
            return ToolResult.fail(
                f"无法读取 LLM 配置：{exc}", error_category="config", error_code="CONFIG_LOAD_FAILED"
            )
        groups = task_entry_groups(targets, mode=mode, config=config, memberships=memberships)
        if not (groups.translate or groups.polish):
            return ToolResult.fail("本次作用域没有可处理的词条。")
        preflight = preflight_ai_run(
            mode, config, (*groups.translate, *groups.polish), mixed_has_translation=bool(groups.translate)
        )
        if preflight.blocking_issues:
            issue = preflight.blocking_issues[0]
            return ToolResult.fail(
                preflight.blocking_reason,
                error_category="config",
                error_code="API_KEY_MISSING"
                if issue.code is AiPreflightCode.MISSING_API_KEY
                else issue.code.value.upper(),
                recovery_action="请检查 AI 翻译设置和运行条件。",
            )
        return launch_translation_task(
            ctx,
            collection,
            groups,
            config,
            mode=mode,
            profile=args.get("profile"),
            intensity=external_intensity(config.pp_polish_level),
            strategy=config.pp_strategy,
            manager=self._task_mgr,
        )

    def get_task_result(self, args, ctx):
        from .translation_task_results import result_view

        try:
            return ToolResult.ok("任务成果查询完成", data=result_view(ctx, args.get("result_id")))
        except Exception as exc:
            return ToolResult.fail(str(exc), error_code="TASK_RESULT_UNAVAILABLE")

    def merge_task_result(self, args, ctx):
        from .translation_task_merge import merge_saved_results
        from .translation_task_results import load_task_result

        result_id = args.get("result_id")
        if not result_id:
            return ToolResult.fail("请指定 result_id。")
        try:
            store, record, payload = load_task_result(ctx, result_id)
            summary, warning = merge_saved_results(ctx, store, record, payload, policy=args.get("policy"))
            message = {
                "staged-unsaved": "任务成果已应用，等待项目保存",
                "acknowledgement-pending": "任务应用已处理，回执待同步",
                "conflicted": "任务成果存在待处理的冲突",
                "discarded-or-superseded": "原应用已撤销或被后续编辑替换",
            }.get(summary.get("application_state"), "已合入保存的任务成果")
            return ToolResult(
                success=True,
                partial=record.get("parse_outcome") == "partial" or bool(summary.get("pending_count")),
                message=message,
                data={
                    "result_id": result_id,
                    "merge": summary,
                    "parse_outcome": record.get("parse_outcome"),
                    "parse_diagnostics": record.get("parse_diagnostics", []),
                },
                warnings=[warning] if warning else None,
            )
        except Exception as exc:
            return ToolResult.fail(str(exc), data={"result_id": result_id}, error_code="TASK_RESULT_MERGE_FAILED")

    def stop_task(self, args: dict, ctx) -> ToolResult:
        """停止/暂停/恢复当前调用者拥有的任务。"""
        return control_tasks(args, ctx, self._task_mgr or TaskManager())

    def _action_label(self, action: str) -> str:
        """action → 中文标签。"""
        return action_label(action)

    # ── 查询状态 ──────────────────────────────────────────────────

    def get_task_status(self, args: dict, ctx) -> ToolResult:
        """查询当前调用者会话内的翻译任务状态。"""
        return get_scoped_task_status(args, ctx, self._task_mgr or TaskManager())

    def get_translation_config(self, args: dict, ctx) -> ToolResult:
        from .translation_settings import TranslationSettings

        return TranslationSettings().get_translation_config(args, ctx)

    def set_translation_config(self, args: dict, ctx) -> ToolResult:
        from .translation_settings import TranslationSettings

        return TranslationSettings().set_translation_config(args, ctx)

    def set_term_config(self, args: dict, ctx) -> ToolResult:
        from .translation_settings import TranslationSettings

        return TranslationSettings().set_term_config(args, ctx)

    def set_scope(self, args: dict, ctx) -> ToolResult:
        from .translation_settings import TranslationSettings

        return TranslationSettings().set_scope(args, ctx)

    def get_scope_preview(self, args: dict, ctx) -> ToolResult:
        from .translation_settings import TranslationSettings

        return TranslationSettings().get_scope_preview(args, ctx)


# ═══════════════════════════════════════════════════════════════════
#  无状态 controller + 模块级 wrapper（保持向后兼容）
# ═══════════════════════════════════════════════════════════════════

_translator_ctrl = TranslationController()


# ── 模块级 wrapper 函数（@require_collection 装饰在此处，因装饰器不支持实例方法） ──


@require_runtime_context
@require_collection
def _tool_start_translation(args: dict, ctx, collection) -> ToolResult:
    return _translator_ctrl.start_translation(args, ctx, collection)


@require_runtime_context
@require_collection
def _tool_start_polish(args: dict, ctx, collection) -> ToolResult:
    return _translator_ctrl.start_polish(args, ctx, collection)


@require_runtime_context
def _tool_stop_task(args: dict, ctx) -> ToolResult:
    return _translator_ctrl.stop_task(args, ctx)


@require_runtime_context
def _tool_get_task_status(args: dict, ctx) -> ToolResult:
    return _translator_ctrl.get_task_status(args, ctx)


@require_runtime_context
def _tool_get_task_result(args: dict, ctx) -> ToolResult:
    return _translator_ctrl.get_task_result(args, ctx)


@require_runtime_context
def _tool_merge_task_result(args: dict, ctx) -> ToolResult:
    return _translator_ctrl.merge_task_result(args, ctx)


@require_runtime_context
def _tool_get_translation_config(args: dict, ctx) -> ToolResult:
    return _translator_ctrl.get_translation_config(args, ctx)


@require_runtime_context
def _tool_set_translation_config(args: dict, ctx) -> ToolResult:
    return _translator_ctrl.set_translation_config(args, ctx)


@require_runtime_context
def _tool_set_term_config(args: dict, ctx) -> ToolResult:
    return _translator_ctrl.set_term_config(args, ctx)


@require_runtime_context
def _tool_set_scope(args: dict, ctx) -> ToolResult:
    return _translator_ctrl.set_scope(args, ctx)


@require_runtime_context
def _tool_get_scope_preview(args: dict, ctx) -> ToolResult:
    return _translator_ctrl.get_scope_preview(args, ctx)


def _register_translator_tools():
    from ..tool_registry import ToolRegistry

    handlers = {
        "start_translation": _tool_start_translation,
        "start_polish": _tool_start_polish,
        "stop_task": _tool_stop_task,
        "get_task_status": _tool_get_task_status,
        "get_task_result": _tool_get_task_result,
        "merge_task_result": _tool_merge_task_result,
        "get_translation_config": _tool_get_translation_config,
        "set_translation_config": _tool_set_translation_config,
        "set_scope": _tool_set_scope,
        "get_scope_preview": _tool_get_scope_preview,
        "set_term_config": _tool_set_term_config,
    }
    ToolRegistry.register_tools(
        "translator",
        [{**spec, "execute": handlers[spec["name"]]} for spec in translator_tool_specs()],
    )


_register_translator_tools()
