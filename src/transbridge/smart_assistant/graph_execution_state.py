# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Durable progress for one graph run, shared by its scheduler and node workers."""

from __future__ import annotations

import json
import threading

from transbridge.application.tasks import CheckpointExpectation, CheckpointFrontier, CheckpointRecord

from .checkpoint_manager import CheckpointManager
from .graph_loop_scope import LoopScope
from .graph_types import LoopNode, StepResult


class GraphExecutionState:
    def __init__(
        self,
        manager: CheckpointManager,
        identity: CheckpointExpectation,
        *,
        explicit_routes: frozenset[str] = frozenset(),
        root_scope: LoopScope = LoopScope(),
    ):
        self._manager = manager
        self._identity = identity
        self.root_scope = root_scope
        self._lock = threading.Lock()
        record = manager.load_record(identity.run_id, expected=identity)
        frontier = record.frontier if record else CheckpointFrontier()
        self._ready = frontier.ready
        self._running = frontier.running
        self._completed = set(frontier.completed)
        self._revision = record.revision if record else 0
        self._branches = dict(record.branch_decisions) if record else {}
        self._iterations = dict(record.loop_counters) if record else {}
        self._confirmations = dict(record.hitl_results) if record else {}
        self._results: dict[str, StepResult] = {}
        if record:
            for node_id, value in record.graph_results:
                data = json.loads(value)
                self._results[node_id] = StepResult(
                    step_id=int(data["step_id"]),
                    tool=str(data["tool"]),
                    success=bool(data["success"]),
                    message=str(data["message"]),
                    data=data.get("data"),
                    duration_ms=int(data.get("duration_ms", 0)),
                    agent_instance_id=str(data.get("agent_instance_id", "")),
                )
            self._restore_inline_results(explicit_routes)

    def _restore_inline_results(self, routes: frozenset[str]) -> None:
        """Earlier V2 executors committed the selected tool's result under the condition ID."""
        for route in routes.intersection(self._completed, self._results, self._branches):
            result = self._results.pop(route)
            target = self._branches[route]
            while target not in self._completed:
                self._completed.add(target)
                if target not in routes or target not in self._branches:
                    self._results[target] = result
                    break
                target = self._branches[target]

    def pending(self) -> list[str]:
        with self._lock:
            return list(dict.fromkeys((*self._running, *self._ready)))

    def completed_nodes(self) -> set[str]:
        with self._lock:
            return set(self._completed)

    def results(self) -> dict[str, StepResult]:
        with self._lock:
            return self._results.copy()

    def set_frontier(self, *, ready=(), running=()) -> None:
        with self._lock:
            self._ready = tuple(dict.fromkeys(ready))
            self._running = tuple(dict.fromkeys(running))
            self._save_locked()

    def complete_node(self, node_id: str, result: StepResult | None) -> int:
        with self._lock:
            if result is not None:
                self._results[node_id] = result
            self._completed.add(node_id)
            self._save_locked()
            count = len(self._completed)
        self._manager.inject("node_completed", self._identity.run_id)
        return count

    def branch(self, node_id: str) -> str | None:
        with self._lock:
            return self._branches.get(node_id)

    def branch_decisions(self) -> dict[str, str]:
        with self._lock:
            return self._branches.copy()

    def record_branch(self, node_id: str, target: str) -> None:
        with self._lock:
            self._branches[node_id] = target
            self._save_locked()
        self._manager.inject("branch_decision", self._identity.run_id)

    def loop_started(self, node_id: str) -> bool:
        with self._lock:
            return node_id in self._iterations

    def loop_position(self, node: LoopNode, *, scope: LoopScope = LoopScope()) -> tuple[int, StepResult | None]:
        key = scope.key(node.node_id)
        with self._lock:
            iteration = self._iterations.get(key, 0)
            result = self._results.get(key) if iteration else None
            if iteration and result is None:
                # Older V2 records stored the result under the last completed sub-node only.
                previous = scope.iteration(node.node_id, iteration - 1)
                for child in reversed(node.sub_nodes):
                    result = self._results.get(previous.key(child.node_id))
                    if result is None and key == node.node_id and previous.owns_flat_result(child.node_id):
                        result = self._results.get(child.node_id)
                    if result is not None:
                        break
            return iteration, result

    def start_iteration(self, node_id: str, iteration: int) -> None:
        with self._lock:
            self._iterations[node_id] = iteration
            self._save_locked()
        self._manager.inject("loop_iteration", self._identity.run_id)

    def complete_iteration(
        self, node_id: str, next_iteration: int, children: dict[str, StepResult], *, scope: LoopScope = LoopScope()
    ) -> StepResult:
        """Publish the complete body and its last result together with the counter."""
        result = next(reversed(children.values()))
        key = scope.key(node_id)
        body = scope.iteration(node_id, next_iteration - 1)
        with self._lock:
            if next_iteration > 1:
                # Only the last completed iteration and an in-flight one can be resumed.
                old = scope.iteration(node_id, next_iteration - 2)
                for entries in (self._branches, self._confirmations, self._iterations, self._results):
                    for obsolete in [name for name in entries if name.startswith(old.prefix)]:
                        del entries[obsolete]
            self._iterations[key] = next_iteration
            self._results.update((body.key(name), value) for name, value in children.items())
            self._results[key] = result
            self._save_locked()
        self._manager.inject("loop_iteration_completed", self._identity.run_id)
        return result

    def confirmation(self, node_id: str) -> str | None:
        with self._lock:
            return self._confirmations.get(node_id)

    def record_confirmation(self, node_id: str, choice: str) -> None:
        with self._lock:
            self._confirmations[node_id] = choice
            self._save_locked()
        self._manager.inject("hitl_result", self._identity.run_id)

    def _save_locked(self) -> None:
        ready = tuple(node_id for node_id in self._ready if node_id not in self._completed)
        running = tuple(node_id for node_id in self._running if node_id not in self._completed and node_id not in ready)
        record = CheckpointRecord(
            run_id=self._identity.run_id,
            owner=self._identity.owner,
            spec_fingerprint=self._identity.spec_fingerprint,
            input_fingerprint=self._identity.input_fingerprint,
            revision=self._revision + 1,
            frontier=CheckpointFrontier(ready=ready, running=running, completed=tuple(sorted(self._completed))),
            completed_commit_ids=frozenset(self._completed),
            branch_decisions=tuple(sorted(self._branches.items())),
            loop_counters=tuple(sorted(self._iterations.items())),
            hitl_results=tuple(sorted(self._confirmations.items())),
            graph_results=tuple(
                (node_id, self._manager.serialize_step_result(self._results[node_id]))
                for node_id in sorted(self._results)
            ),
        )
        self._manager.save_record(record)
        self._revision = record.revision
