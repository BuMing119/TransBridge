# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Expose only the active desktop project's previously checked Nexus status."""

import logging

from transbridge.application.tools.nexus_status import StatusScope, StatusUnavailable

from ..tool_registry import ToolRegistry
from .types import ExecutionContext, ToolResult

_logger = logging.getLogger(__name__)


def _tool_get_nexus_status(args: dict, ctx: ExecutionContext) -> ToolResult:
    if args:
        return ToolResult.fail("仅支持查询当前工程状态，无需参数。", error_code="INVALID_ARGUMENTS")
    app = ctx.app_context if isinstance(ctx, ExecutionContext) else ctx
    query = getattr(app, "nexus_status", None)
    if query is None:
        return ToolResult.fail("请从桌面工作台查询 Nexus Mods 状态。", error_code="RUNTIME_CONTEXT_REQUIRED")

    def snapshot() -> StatusScope | None:
        identity = app.active_version_identity
        if not identity or not app.nexus_binding:
            return None
        if isinstance(ctx, ExecutionContext) and identity != ctx.captured_version_identity:
            return None
        return StatusScope(*identity, app.nexus_binding, app.project_revision, app.variant_revision)

    try:
        details = query.run(lambda: ExecutionContext.call_on_app_thread(app, snapshot))
    except StatusUnavailable as exc:
        return ToolResult.fail(str(exc), error_code="NEXUS_STATUS_UNAVAILABLE")
    except Exception as exc:
        # Storage and credential errors can contain private paths or authorization material.
        _logger.warning("Cannot read the current project's Nexus status (%s)", type(exc).__name__)
        return ToolResult.fail("读取本地状态失败，请在汉化管理中检查。", error_code="NEXUS_STATUS_FAILED")
    return ToolResult.ok("所选翻译版本的本地记录，未联网刷新。", data={"details": details, "cached": True})


ToolRegistry.register_tools(
    "nexus",
    [
        {
            "name": "get_nexus_status",
            "display_name": "查询 Nexus Mods 状态",
            "description": (
                "①Read cached Nexus Mods update and release status. "
                "②No arguments. Only the connected account and the active project's saved translation version. "
                "③Returns details with original, translation, check_failed and checked_at (Unix seconds). "
                "State the check time and uncertainty. This tool cannot refresh, download or publish."
            ),
            "execute": _tool_get_nexus_status,
            "permission": "read",
            "request_scope": "target",
            "desktop_only": True,
        }
    ],
)
