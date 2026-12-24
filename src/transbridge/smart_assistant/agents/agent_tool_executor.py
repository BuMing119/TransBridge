# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Execute only scoped queries. Re-check the exact tool before reading."""

from dataclasses import replace

from transbridge.application.assistant_agents.ports import InvestigationReader

from ..guardrails.input_validator import InputValidationGuard
from ..guardrails.output_validator import OutputValidationGuard
from ..guardrails.permission import PermissionGuard
from ..tools.base import ToolResult, execute_with_guardrails
from .agent_tool_view import AgentToolView


def execute_query(view: AgentToolView, reader: InvestigationReader, call) -> dict:
    spec = view.get(call.name)
    if spec is None:
        raise PermissionError("查询未获授权")

    def read(arguments, _context):
        view.require_current()
        return ToolResult(True, "", reader.execute(call.name, arguments))

    guards = [PermissionGuard(registry=view), InputValidationGuard(registry=view), OutputValidationGuard()]
    result = execute_with_guardrails(replace(spec, execute=read), call.arguments, None, guards)
    if not result.success or not isinstance(result.data, dict):
        raise ValueError(result.message or "无效的查询结果")
    return result.data
