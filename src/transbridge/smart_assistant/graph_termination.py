# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Preserve an explicit human stop across checkpoint recovery and dependent steps."""

from __future__ import annotations

from .graph_execution_state import GraphExecutionState
from .graph_types import ConditionNode, GraphSpec, HumanConfirmNode, LoopNode, NodeSpec, StepResult

TERMINATE_CHOICE = "终止"


def confirmation_result(step_id: int, decision: str) -> StepResult:
    return StepResult(
        step_id=step_id,
        tool="human_confirm",
        success=decision != TERMINATE_CHOICE,
        message=f"用户选择: {decision}",
        data={"decision": decision},
    )


def saved_loop_termination(loop: LoopNode, node_map: dict[str, NodeSpec], state: GraphExecutionState) -> str | None:
    """Find a nested stop before replaying any enclosing body's side effects."""
    if not state.loop_started(loop.node_id):
        return None
    pending = [(loop, state.root_scope, frozenset())]
    while pending:
        node, scope, ancestors = pending.pop()
        if id(node) in ancestors:
            continue
        path = ancestors | {id(node)}
        if isinstance(node, LoopNode):
            iteration, _ = state.loop_position(node, scope=scope)
            body = scope.iteration(node.node_id, iteration)
            pending.extend((child, body, path) for child in reversed(node.sub_nodes))
        elif isinstance(node, ConditionNode):
            target = state.branch(scope.key(node.node_id))
            if target is None and scope.allows_flat_stop(node.node_id):
                # A legacy path may prove a stop. Never use it to authorize dispatch.
                target = state.branch(node.node_id)
            if target in (node.true_node, node.false_node) and target in node_map:
                pending.append((node_map[target], scope, path))
        elif isinstance(node, HumanConfirmNode):
            decision = state.confirmation(scope.key(node.node_id))
            if decision is None and scope.allows_flat_stop(node.node_id):
                decision = state.confirmation(node.node_id)
            if decision == TERMINATE_CHOICE:
                return node.node_id
    return None


def blocked_by_termination(graph: GraphSpec, results: dict[str, StepResult]) -> set[str]:
    """Trace dependencies through skipped nodes without changing their checkpoint payloads."""
    blocked = {
        node_id
        for node_id, result in results.items()
        if not result.success and result.tool == "human_confirm" and result.data == {"decision": TERMINATE_CHOICE}
    }
    if not blocked:
        return blocked
    dependents: dict[str, list[str]] = {}
    for edge in graph.edges:
        if edge.edge_type != "loop_back":
            dependents.setdefault(edge.from_node, []).append(edge.to_node)
    pending = list(blocked)
    while pending:
        for target in dependents.get(pending.pop(), ()):
            if target not in blocked:
                blocked.add(target)
                pending.append(target)
    return blocked
