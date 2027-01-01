# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from transbridge.application.assistant_requests.models import RequestError
from transbridge.application.assistant_requests.operation_confirmation import (
    OperationConfirmation,
    operation_confirmation,
)
from transbridge.application.tools.contracts import ToolInvocation

from ..tool_registry import ToolRegistry
from .base import GuardMiddleware, GuardResult


class PermissionGuard(GuardMiddleware):
    def __init__(
        self, enable_admin_confirm: bool = True, write_require_confirm: bool = False, *, registry=ToolRegistry
    ):
        self._registry = registry
        # Retain the constructor keyword for callers. Administrative decisions are mandatory.
        self._write_require_confirm = write_require_confirm

    def confirmation(self, step):
        tool_name = step.get("tool", "")
        return operation_confirmation(
            tool_name, step.get("args", {}), self._registry.get(tool_name), confirm_writes=self._write_require_confirm
        )

    def before_execute(self, step, ctx) -> GuardResult:
        try:
            policy = self.confirmation(step)
        except RequestError as error:
            return GuardResult(False, str(error), code=error.code)
        if policy is OperationConfirmation.ADMIN:
            return self._confirm_or_request(step, ctx, "admin")
        if policy is OperationConfirmation.REQUIRED:
            return self._confirm_or_request(step, ctx, "write")
        return GuardResult(True)

    @staticmethod
    def _confirm_or_request(step, ctx, level: str) -> GuardResult:
        request_context = getattr(ctx, "request_context", None)
        owner_id = getattr(request_context, "owner_id", "") or getattr(ctx, "owner_id", "")
        plan_hash = getattr(ctx, "plan_hash", "")
        invocation = ToolInvocation(
            tool_name=step.get("tool", ""),
            arguments=step.get("args", {}),
            owner_id=owner_id,
            plan_hash=plan_hash,
        )
        authority = getattr(ctx, "confirmation_authority", None)
        token = getattr(ctx, "confirmation_token", None)
        if authority is None or token is None:
            label = "写入" if level == "write" else "管理级"
            return GuardResult(
                False,
                f"需要{label}权限确认",
                requires_confirmation=level,
                code="CONFIRMATION_REQUIRED",
            )
        decision = authority.consume(
            token,
            owner_id=owner_id,
            request_hash=invocation.request_hash,
        )
        ctx.confirmation_token = None
        if decision.allowed:
            return GuardResult(True, code=decision.code)
        return GuardResult(False, decision.reason, code=decision.code)

    def after_execute(self, step, result, ctx) -> GuardResult:
        return GuardResult(True)
