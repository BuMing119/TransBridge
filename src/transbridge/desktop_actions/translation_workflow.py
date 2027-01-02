# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Translate, mix and proofread using the same workflow in the desktop workbench."""

from transbridge.application.preflight.ai import AiPreflightCode, preflight_ai_run
from transbridge.application.security import diagnostic_exception_text
from transbridge.application.translation.task_scope import task_entry_groups

from .execution.input_prerequisites import source_input_failure
from .execution.translation_options import external_intensity, translation_config
from .execution.translation_scope import translation_candidates
from .execution.translation_task_run import launch_translation_task
from .execution.types import DesktopResult


def start_translation(args, ctx, collection, *, mode, admit):
    """Resolve, preflight and submit one source through the desktop AI executor."""
    try:
        _, targets, memberships = translation_candidates(args, ctx, collection, mode=mode)
    except ValueError as exc:
        return DesktopResult.fail(str(exc))
    if not targets:
        return DesktopResult.fail(
            "没有可润色的词条符合本次作用域。" if mode == "polish" else "本次作用域没有可处理的词条。"
        )
    missing = source_input_failure(targets)
    if missing is not None:
        return missing

    try:
        config = translation_config(mode, args)
    except Exception as exc:
        return DesktopResult.fail(
            f"无法读取 LLM 配置：{diagnostic_exception_text(exc)}",
            error_code="CONFIG_LOAD_FAILED",
        )
    groups = task_entry_groups(targets, mode=mode, config=config, memberships=memberships)
    if not (groups.translate or groups.polish):
        return DesktopResult.fail("本次作用域没有可处理的词条。")
    preflight = preflight_ai_run(
        mode, config, (*groups.translate, *groups.polish), mixed_has_translation=bool(groups.translate)
    )
    if preflight.blocking_issues:
        issue = preflight.blocking_issues[0]
        return DesktopResult.fail(
            preflight.blocking_reason,
            error_code="API_KEY_MISSING" if issue.code is AiPreflightCode.MISSING_API_KEY else issue.code.value.upper(),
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
        admit=admit,
    )
