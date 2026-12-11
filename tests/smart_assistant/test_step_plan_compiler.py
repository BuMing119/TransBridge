from __future__ import annotations

import pytest

from transbridge.smart_assistant.graph_executor import GraphExecutor
from transbridge.smart_assistant.graph_types import ActionNode, EdgeSpec
from transbridge.smart_assistant.step_plan_compiler import compile_step_plan


def test_linear_saved_plan_preserves_nodes_and_checkpoint_identity():
    graph = compile_step_plan([
        {"id": 7, "tool": "read", "args": {"x": 1}, "retry": False, "agent": "A"},
        {"id": 2, "tool": "write"},
    ])
    assert graph.nodes == [
        ActionNode("step_7", "action", "read", {"x": 1}, "A", False),
        ActionNode("step_2", "action", "write"),
    ]
    assert graph.entry_node == "step_7"
    assert graph.edges == [EdgeSpec("step_7", "step_2")]
    assert graph.graph_id == "linear_3d58b23151ac112cbe29a65f"
    assert GraphExecutor.graph_spec_fingerprint(graph) == (
        "sha256:8e98983da1ae759f678d70ab7ede7bf0105176eb5c424e8de9cbb42d7175c375"
    )


def test_dag_saved_plan_preserves_synthetic_entry_and_checkpoint_identity():
    graph = compile_step_plan([{"id": 7, "tool": "read"}, {"id": 2, "tool": "write", "depends_on": [7]}])
    assert graph.entry_node == "__start__"
    assert graph.nodes[0] == ActionNode("__start__", "action", "__builtin__noop")
    assert graph.edges == [EdgeSpec("step_7", "step_2"), EdgeSpec("__start__", "step_7")]
    assert graph.graph_id == "dag_d6ddb9a8e98e2c7bc93034d1"
    assert GraphExecutor.graph_spec_fingerprint(graph) == (
        "sha256:4e655f1fb1e0708819d56fad9ace4657ec91c59d049433a0142344586dabaccc"
    )


def test_saved_plan_unknown_target_remains_an_independent_root(caplog):
    graph = compile_step_plan([{"id": 11, "depends_on": [999]}, {"id": 2}])
    assert [node.node_id for node in graph.nodes] == ["__start__", "step_11", "step_2"]
    assert {edge.to_node for edge in graph.edges if edge.from_node == "__start__"} == {"step_11", "step_2"}
    assert "999" in caplog.text


def test_saved_plan_with_dependency_cycle_is_rejected():
    with pytest.raises(ValueError, match="循环依赖"):
        compile_step_plan([{"id": 12, "depends_on": [3]}, {"id": 3, "depends_on": [12]}])
