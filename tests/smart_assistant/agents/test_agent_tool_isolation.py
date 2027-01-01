# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from dataclasses import replace

import pytest

from transbridge.application.assistant_agents.capabilities import INTERNAL_TOOLS
from transbridge.infra.llm_tool_calling import LlmToolCall
from transbridge.smart_assistant.agents.agent_tool_executor import execute_query
from transbridge.smart_assistant.agents.agent_tool_view import AgentToolView
from transbridge.smart_assistant.mcp.adapter import MCPAdapter, MCPInvalidParams
from transbridge.smart_assistant.tool_registry import ToolSpec

from .test_agent_loop import sample


def test_repeated_registration_never_exposes_private_tools_or_role_presets():
    from transbridge.smart_assistant import agents
    from transbridge.smart_assistant.tool_registry import ToolRegistry
    from transbridge.smart_assistant.tools import register_all

    register_all()
    register_all()
    assert not hasattr(agents, "AgentRegistry")
    assert INTERNAL_TOOLS.isdisjoint(spec.name for spec in ToolRegistry.list_all())


@pytest.mark.parametrize(
    "name", ["set_filters", "stop_task", "get_tool_help", "delegate_agents", "editor:read_entries"]
)
def test_guesses_never_reach_a_reader(name):
    run, reader = sample()
    view = AgentToolView(run, reader.definitions, lambda r: r.capabilities)
    with pytest.raises(PermissionError):
        execute_query(view, reader, LlmToolCall("a", name, {}))
    with pytest.raises(ValueError):
        execute_query(view, reader, LlmToolCall("b", "query_scoped_entries", {"scope": "all"}))


def test_revocation_after_listing_blocks_query():
    run, reader = sample()
    grants = set(run.capabilities)
    view = AgentToolView(run, reader.definitions, lambda r: grants)
    assert {d.name for d in view.definitions()} == grants
    grants.clear()
    with pytest.raises(PermissionError):
        execute_query(view, reader, LlmToolCall("a", "query_scoped_entries", {}))


def test_mcp_does_not_expose_internal_reads_or_call_revoked_entries():
    class Registry:
        specs = {
            n: ToolSpec(n, n, n, {}, execute=lambda *_: pytest.fail("unexpected call"))
            for n in INTERNAL_TOOLS | {"ordinary"}
        }

        def list_all(self):
            return self.specs.values()

        def get(self, name, namespace=None):
            return self.specs.get(name)

    registry = Registry()
    legacy = MCPAdapter(registry, ctx=object())
    formal = MCPAdapter(registry, binding=object())
    assert [t["name"] for t in legacy.list_tools()] == ["ordinary"]
    assert not INTERNAL_TOOLS.intersection(t["name"] for t in formal.list_tools())
    for name in INTERNAL_TOOLS:
        assert legacy.call_tool(name, {})["isError"]
        with pytest.raises(MCPInvalidParams):
            formal.call_tool(name, {})
    registry.specs["ordinary"] = replace(registry.specs["ordinary"], available=False)
    with pytest.raises(MCPInvalidParams):
        legacy.call_tool("ordinary", {})
