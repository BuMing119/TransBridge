# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Policy for accepting a reply to a scoped tool confirmation request."""

from .tools.base import ToolResult
from .tools.terminology_approval import REVIEW_ACTIONS


def confirmation_rejection(
    tool_name: str,
    permission_label: str,
    *,
    initial_context,
    current_context,
    confirmed: bool,
    elapsed: float,
    ttl: float,
) -> ToolResult | None:
    """Check the captured scope first, then apply refusal and expiry semantics."""
    if tool_name in REVIEW_ACTIONS and initial_context != current_context:
        return ToolResult.fail(
            "确认期间会话或术语作用域已变化",
            error_category="permission",
            error_code="CONFIRMATION_SCOPE_CHANGED",
        )
    if not confirmed or elapsed > ttl:
        return ToolResult.fail(
            f"用户拒绝或确认超时，未执行{permission_label}操作: {tool_name}",
            error_category="permission",
            error_code="CONFIRMATION_EXPIRED" if confirmed else "CONFIRMATION_DENIED",
        )
    return None
