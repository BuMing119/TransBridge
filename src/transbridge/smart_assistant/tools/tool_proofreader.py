# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read task quality summaries and the desktop's exported report catalog."""

from __future__ import annotations

from .base import ToolResult, require_runtime_context


class ProofreaderController:
    def get_quality_report(self, args: dict, ctx) -> ToolResult:
        from transbridge.application.tasks.translation_reports import TranslationReports

        from .translation_task_results import _caller, _result_location

        try:
            app, context = _caller(ctx)
        except ValueError as exc:
            return ToolResult.fail(str(exc), error_code="TASK_RESULT_SCOPE_REQUIRED")
        identity = getattr(app, "active_version_identity", None)
        if getattr(ctx, "_target_version_identity", identity) != identity:
            return ToolResult.fail("工程版本已切换，请重新查询报告。", error_code="TASK_RESULT_SCOPE_REQUIRED")
        if identity is None:
            return ToolResult.ok("暂无质量报告", data={"reports": []})
        try:
            reports = TranslationReports(_result_location(app), context, identity)
            record = reports.load(ended_only=True)
            if record is None:
                return ToolResult.ok("暂无质量报告", data={"reports": []})
            summaries = reports.summaries(record)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return ToolResult.fail(f"无法读取任务质量报告：{exc}", error_code="TASK_RESULT_UNAVAILABLE")
        return ToolResult.ok(
            "已读取任务质量报告" if summaries else "该任务没有已保存的质量报告条目",
            data={
                "result_id": record["task_id"],
                "state": record["state"],
                "error": record.get("error", ""),
                "reports": summaries,
            },
        )

    def list_quality_reports(self, args: dict, ctx) -> ToolResult:
        """List the newest workbooks shown in the desktop report history."""
        from transbridge.ai_translator.report_history import exported_report_page

        from .translation_task_results import _caller

        try:
            _caller(ctx)
        except ValueError as exc:
            return ToolResult.fail(str(exc), error_code="TASK_RESULT_SCOPE_REQUIRED")
        try:
            files = exported_report_page(limit=args.get("limit", 50))["files"]
        except ValueError as exc:
            return ToolResult.fail(str(exc))
        except OSError:
            return ToolResult.fail(
                "无法读取历史报告目录，请检查目录访问权限。", error_code="REPORT_HISTORY_UNAVAILABLE"
            )
        return ToolResult.ok(f"已列出 {len(files)} 份报告" if files else "暂无历史报告", data={"files": files})


_proofreader_ctrl = ProofreaderController()


@require_runtime_context
def _tool_get_quality_report(args: dict, ctx) -> ToolResult:
    return _proofreader_ctrl.get_quality_report(args, ctx)


@require_runtime_context
def _tool_list_quality_reports(args: dict, ctx) -> ToolResult:
    return _proofreader_ctrl.list_quality_reports(args, ctx)


def _register_proofreader_tools() -> None:
    from ..tool_registry import ToolRegistry

    ToolRegistry.register_tools(
        "proofreader",
        [
            {
                "name": "get_quality_report",
                "display_name": "质量报告",
                "description": "Read the latest saved AI task quality report for this session and project version.",
                "execute": _tool_get_quality_report,
                "permission": "read",
                "parameters": {},
            },
            {
                "name": "list_quality_reports",
                "display_name": "历史报告",
                "description": "List exported Excel files in the desktop AI translation report history across plugins, "
                "newest first. Returns name, report type, plugin, time and size. Optional limit, default 50.",
                "execute": _tool_list_quality_reports,
                "permission": "read",
                "parameters": {
                    "limit": {"type": "int", "required": False, "description": "Maximum number of reports to return"}
                },
            },
        ],
    )


_register_proofreader_tools()
