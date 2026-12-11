# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compile saved assistant plan steps into the graph consumed by the scheduler."""

from __future__ import annotations

from collections import deque
import hashlib
import json
import logging

from .checkpoint_manager import CheckpointManager
from .graph_types import ActionNode, EdgeSpec, GraphSpec

_START_NODE = "__start__"


def _graph_id(prefix: str, steps: list[dict]) -> str:
    # Existing checkpoint identities depend on this serialization.
    payload = CheckpointManager.serialize_value(steps)
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"{prefix}_{hashlib.sha256(encoded).hexdigest()[:24]}"


def compile_step_plan(steps: list[dict]) -> GraphSpec:
    """Preserve step order and legacy handling of missing dependency targets."""
    nodes = [
        ActionNode(
            node_id=f"step_{step['id']}",
            node_type="action",
            tool=step.get("tool", "?"),
            args=step.get("args", {}),
            agent=step.get("agent"),
            retry=step.get("retry", True),
        )
        for step in steps
    ]
    if not any(step.get("depends_on") for step in steps):
        edges = [EdgeSpec(before.node_id, after.node_id) for before, after in zip(nodes, nodes[1:])]
        return GraphSpec(_graph_id("linear", steps), nodes, edges, nodes[0].node_id if nodes else "")

    # Keep the existing root-edge order: it is part of the checkpoint fingerprint.
    node_ids = {node.node_id for node in nodes}
    adjacency: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
    in_degree = dict.fromkeys(node_ids, 0)
    edges = []
    for step, node in zip(steps, nodes, strict=True):
        dependencies = step.get("depends_on", [])
        if not isinstance(dependencies, list):
            continue
        for dependency in dependencies:
            source = f"step_{dependency}"
            if source not in node_ids:
                logging.getLogger(__name__).warning("步骤 %s 依赖未知步骤 %s，忽略该依赖", step["id"], dependency)
                continue
            edges.append(EdgeSpec(source, node.node_id))
            adjacency[source].append(node.node_id)
            in_degree[node.node_id] += 1

    roots = [node_id for node_id, degree in in_degree.items() if degree == 0]
    ready = deque(roots)
    visited = 0
    while ready:
        visited += 1
        for target in adjacency[ready.popleft()]:
            in_degree[target] -= 1
            if in_degree[target] == 0:
                ready.append(target)
    if visited != len(nodes):
        remaining = [node_id for node_id, degree in in_degree.items() if degree > 0]
        raise ValueError(f"检测到步骤间循环依赖，涉及节点: {remaining}")

    nodes.insert(0, ActionNode(_START_NODE, "action", "__builtin__noop"))
    edges.extend(EdgeSpec(_START_NODE, node_id) for node_id in roots)
    return GraphSpec(_graph_id("dag", steps), nodes, edges, _START_NODE)
