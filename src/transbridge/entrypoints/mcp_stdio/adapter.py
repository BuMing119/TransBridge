# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""MCP transport adapter over headless application operations."""

import json
from typing import Any

from transbridge.application.contracts import OperationOutcome
from transbridge.application.security import project_business_data
from transbridge.bootstrap.entrypoints import EntrypointBinding, EntrypointOperations


class MCPInvalidParams(ValueError):
    """A tool invocation cannot be mapped to an application operation."""


class MCPAdapter:
    """Expose the two read-only operations bound to this process."""

    def __init__(self, *, binding: EntrypointBinding) -> None:
        operations = EntrypointOperations(binding)
        self._tools = {
            "transbridge.capabilities": (
                "Return structured availability reports for this headless runtime.",
                operations.query_capabilities,
            ),
            "transbridge.project-context": (
                "Validate that the request has an explicit Project context.",
                operations.require_project_context,
            ),
        }

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": name,
                "description": description,
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            }
            for name, (description, _) in self._tools.items()
        ]

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(arguments, dict):
            raise MCPInvalidParams("tool arguments must be an object")
        if arguments:
            raise MCPInvalidParams(f"{name} does not accept arguments")
        if name not in self._tools:
            raise MCPInvalidParams(f"unknown tool: {name}")
        _, operation = self._tools[name]
        result = operation()
        structured = project_business_data(result.to_dict())
        return {
            "content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False, separators=(",", ":"))}],
            "structuredContent": structured,
            "isError": result.outcome is not OperationOutcome.COMPLETED,
        }
