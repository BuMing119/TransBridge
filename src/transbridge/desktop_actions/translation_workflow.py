# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Translate, mix and proofread using the same workflow from either desktop client."""

from transbridge.application.preflight.ai import AiPreflightCode, preflight_ai_run
from transbridge.application.security import diagnostic_exception_text
from transbridge.application.translation.task_scope import task_entry_groups
from transbridge.smart_assistant.tools.input_prerequisites import source_input_failure
from transbridge.smart_assistant.tools.translation_options import external_intensity, translation_config
from transbridge.smart_assistant.tools.translation_scope import translation_candidates
from transbridge.smart_assistant.tools.translation_task_run import launch_translation_task
from transbridge.smart_assistant.tools.types import ToolResult


def start_translation(args, ctx, collection, *, mode, manager=None, launch=launch_translation_task, admit=None):
    """Resolve, preflight and submit one source through the desktop AI executor."""
    try:
        _, targets, memberships = translation_candidates(args, ctx, collection, mode=mode)
    except ValueError as exc:
        return ToolResult.fail(str(exc))
    if not targets:
        return ToolResult.fail(
            "没有可润色的词条符合本次作用域。" if mode == "polish" else "本次作用域没有可处理的词条。"
        )
    missing = source_input_failure(ctx, targets)
    if missing is not None:
        return missing

    try:
        config = translation_config(mode, args)
    except Exception as exc:
        return ToolResult.fail(
            f"无法读取 LLM 配置：{diagnostic_exception_text(exc)}",
            error_category="config",
            error_code="CONFIG_LOAD_FAILED",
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
            error_code="API_KEY_MISSING" if issue.code is AiPreflightCode.MISSING_API_KEY else issue.code.value.upper(),
            recovery_action="请检查 AI 翻译设置和运行条件。",
        )
    return launch(
        ctx,
        collection,
        groups,
        config,
        mode=mode,
        profile=args.get("profile"),
        intensity=external_intensity(config.pp_polish_level),
        strategy=config.pp_strategy,
        manager=manager,
        admit=admit,
    )
