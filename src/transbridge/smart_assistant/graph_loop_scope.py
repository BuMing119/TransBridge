# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Address loop-local progress without changing graph node IDs or the V2 envelope."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
import json

from .graph_types import ConditionNode, GraphSpec, LoopNode


def _include_targets(roots: set[str], routes: dict[str, set[str]]) -> frozenset[str]:
    """A shared condition's entire inline chain has multiple callers, even after a single incoming link."""
    pending = list(roots)
    while pending:
        for target in routes.get(pending.pop(), ()):
            if target not in roots:
                roots.add(target)
                pending.append(target)
    return frozenset(roots)


@dataclass(frozen=True, slots=True)
class LoopScope:
    """A dispatch path shared only by children of this particular loop iteration."""

    _reserved: frozenset[str] = frozenset()
    _top_level: frozenset[str] = frozenset()
    _namespace: str = "@loop/"
    prefix: str = ""
    _first: bool = True

    @classmethod
    def for_graph(cls, graph: GraphSpec) -> LoopScope:
        # A flat V2 key can identify a local node only if it has exactly one owner.
        # Count inline targets too, including a target shared by several conditions.
        names = Counter()
        targets = Counter()
        routes: dict[str, set[str]] = {}
        pending = list(graph.nodes)
        expanded = set()
        while pending:
            node = pending.pop()
            names[node.node_id] += 1
            if isinstance(node, LoopNode) and id(node) not in expanded:
                expanded.add(id(node))
                pending.extend(node.sub_nodes)
            elif isinstance(node, ConditionNode):
                choices = {node.true_node, node.false_node} - {""}
                targets.update(choices)
                routes.setdefault(node.node_id, set()).update(choices)

        scheduled = {graph.entry_node}
        for edge in graph.edges:
            if edge.edge_type != "loop_back":
                scheduled.update((edge.from_node, edge.to_node))
        top_level = _include_targets(scheduled, routes)
        shared = {name for name, count in names.items() if count > 1 or targets[name] > 1}
        reserved = top_level | _include_targets(shared, routes)
        namespace = "@loop/"
        while any(name.startswith(namespace) for name in names):
            namespace = "@" + namespace
        return cls(_reserved=reserved, _top_level=top_level, _namespace=namespace)

    def key(self, node_id: str) -> str:
        # Keep top-level IDs and unambiguous first visits readable by existing V2 consumers.
        if not self.prefix or (self._first and node_id not in self._reserved):
            return node_id
        return self.prefix + json.dumps(node_id, ensure_ascii=False)

    def iteration(self, node_id: str, index: int) -> LoopScope:
        segment = json.dumps([node_id, index], ensure_ascii=False, separators=(",", ":"))
        prefix = (self.prefix or self._namespace) + segment + "/"
        first = index == 0 and self.key(node_id) == node_id
        return replace(self, prefix=prefix, _first=first)

    def owns_flat_result(self, node_id: str) -> bool:
        return node_id not in self._reserved

    def allows_flat_stop(self, node_id: str) -> bool:
        """A shared local stop can block replay, but a top-level decision belongs to another path."""
        return node_id not in self._top_level
