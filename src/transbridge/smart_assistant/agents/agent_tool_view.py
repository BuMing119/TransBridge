# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""A child registry never consults the workbench registry, including on misses."""

from transbridge.application.assistant_agents.capabilities import QUERY_NAMES

from ..tool_registry import ToolSpec


class AgentToolView:
    def __init__(self, run, definitions, permission):
        self._run = run
        self._permission = permission
        self._specs = {
            name: ToolSpec(name, name, definition.description, definition.input_schema)
            for name, definition in definitions.items()
            if name in QUERY_NAMES and name == definition.name and name in run.capabilities
        }
        self.require_current()

    def require_current(self):
        names = self._run.capabilities
        if not names or names != self._specs.keys() or not names.issubset(self._permission(self._run)):
            raise PermissionError("调查能力缺失或已撤销")
        if not all(spec.available for spec in self._specs.values()):
            raise PermissionError("调查工具不可用")

    def get(self, name):
        self.require_current()
        return self._specs.get(name)

    def definitions(self):
        self.require_current()
        return tuple(spec.to_llm_tool_definition() for spec in self._specs.values())
