# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Resolve explicit conditional edges for one graph level, including checkpoint recovery."""

from __future__ import annotations

from dataclasses import replace

from .graph_types import ConditionNode, EdgeSpec, GraphSpec, StepResult


def prepare_routes(graph: GraphSpec) -> tuple[GraphSpec, frozenset[str]]:
    """Only explicit conditional edges transfer target execution from inline dispatch to the queue."""
    targets: dict[str, set[str]] = {}
    for edge in graph.edges:
        if edge.edge_type == "conditional":
            targets.setdefault(edge.from_node, set()).add(edge.to_node)
    routes = frozenset(
        node.node_id for node in graph.nodes if isinstance(node, ConditionNode) and node.node_id in targets
    )
    # A graph may spell out just one edge. Both named targets still participate in join barriers.
    extra = []
    for node in graph.nodes:
        if node.node_id in routes:
            for target in (node.true_node, node.false_node):
                if target and target not in targets[node.node_id]:
                    extra.append(EdgeSpec(node.node_id, target, "conditional"))
                    targets[node.node_id].add(target)
    return (replace(graph, edges=[*graph.edges, *extra]) if extra else graph), routes


def _active_graph(graph: GraphSpec, resolved: frozenset[str], decisions: dict[str, str]) -> GraphSpec:
    """Undecided paths still participate in joins. A shared descendant survives any live path."""
    if not resolved:
        return graph

    edges = []
    outgoing: dict[str, list[str]] = {}
    for edge in graph.edges:
        if edge.edge_type == "loop_back":
            continue
        if edge.edge_type == "conditional" and edge.from_node in resolved:
            if edge.to_node != decisions.get(edge.from_node):
                continue
        edges.append(edge)
        outgoing.setdefault(edge.from_node, []).append(edge.to_node)

    reachable = {graph.entry_node}
    pending = [graph.entry_node]
    while pending:
        for target in outgoing.get(pending.pop(), ()):
            if target not in reachable:
                reachable.add(target)
                pending.append(target)
    return replace(
        graph,
        nodes=[node for node in graph.nodes if node.node_id in reachable],
        edges=[edge for edge in edges if edge.from_node in reachable],
    )


class GraphRouting:
    """One level's active paths, shared by admission, condition evaluation and failure handling."""

    def __init__(self, graph: GraphSpec, routes: frozenset[str], completed: set[str], decisions: dict[str, str]):
        self.conditions = routes
        self.graph = _active_graph(graph, routes.intersection(completed), decisions)
        self.node_ids = {node.node_id for node in self.graph.nodes}
        # Older checkpoints can also contain completed nodes on a now inactive path.
        self.total = len(self.node_ids | completed)
        self._predecessors: dict[str, dict[str, None]] = {}
        for edge in self.graph.edges:
            if edge.edge_type != "loop_back":
                self._predecessors.setdefault(edge.to_node, {})[edge.from_node] = None

    def ready_nodes(self, completed: set[str], visited: set[str]) -> list[str]:
        return [
            node_id
            for node_id, required in self._predecessors.items()
            if node_id not in visited and node_id in self.node_ids and required.keys() <= completed
        ]

    def failed_dependencies(self, node_id: str, results: dict[str, StepResult]) -> list[str]:
        return [src for src in self._predecessors.get(node_id, ()) if src in results and not results[src].success]

    def condition_input(self, node_id: str, results: dict[str, StepResult]) -> dict[str, StepResult]:
        """Follow routing-only predecessors. At joins the last declared live input takes precedence."""
        pending = list(self._predecessors.get(node_id, ()))
        seen = {node_id}
        while pending:
            source = pending.pop()
            if source in seen:
                continue
            seen.add(source)
            if source in results:
                return {source: results[source]}
            if source in self.conditions:
                pending.extend(self._predecessors.get(source, ()))
        return {}
