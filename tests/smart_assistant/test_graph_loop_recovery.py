from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
import threading

import pytest

from tests.smart_assistant.test_graph_checkpoint_runtime import Clock, Context, Ids, Registry, executor
from transbridge.application.tasks import (
    GraphWorkloadAdapter,
    GraphWorkloadState,
    JobSpec,
    JobState,
    TaskRuntime,
    ThreadBackend,
)
from transbridge.smart_assistant.checkpoint_manager import CheckpointManager
from transbridge.smart_assistant.graph_checkpoint_identity import checkpoint_expectation
from transbridge.smart_assistant.graph_executor import GraphCheckpointFault
from transbridge.smart_assistant.graph_types import ActionNode, ConditionNode, EdgeSpec, GraphSpec, LoopNode


def loop_graph(*body, limit=3, condition=""):
    loop = LoopNode(
        "loop",
        "loop",
        sub_nodes=list(body) or [ActionNode("body", "action", tool="repeat")],
        max_iterations=limit,
        exit_condition=condition,
    )
    return GraphSpec(
        "loop-recovery",
        [loop, ActionNode("after", "action", tool="after")],
        [EdgeSpec("loop", "after")],
        "loop",
    )


@contextmanager
def graph_run(tmp_path, registry, *, fault=None, writer=CheckpointManager):
    value = executor(registry, writer(tmp_path, fault_injector=fault))
    try:
        yield value
    finally:
        value.shutdown()


def checkpoint(tmp_path, graph):
    identity = checkpoint_expectation(graph, Context(), None)
    record = CheckpointManager(tmp_path).load_record(identity.run_id, expected=identity)
    assert record is not None
    assert record.completed_commit_ids == frozenset(record.frontier.completed)
    return record


def crash_after(tmp_path, registry, graph, iteration, *, writer=CheckpointManager):
    def interrupt(stage, _path):
        if stage == "loop_iteration_completed" and len(registry.calls) == iteration:
            raise GraphCheckpointFault("before node completion")

    with graph_run(tmp_path, registry, fault=interrupt, writer=writer) as value:
        with pytest.raises(GraphCheckpointFault, match="before node completion"):
            value.execute_graph(graph)
    record = checkpoint(tmp_path, graph)
    assert record.frontier.running == ("loop",)
    assert record.frontier.ready == record.frontier.completed == ()
    assert dict(record.loop_counters) == {"loop": iteration}
    assert registry.calls == ["repeat"] * iteration
    return record


def observe_pause(value, monkeypatch):
    # Signal while holding the real condition lock. cancel/resume wakes the actual waiter.
    waiting = threading.Event()
    wait = value._pause_cv.wait

    def observed_wait(timeout=None):
        waiting.set()
        return wait(timeout)

    monkeypatch.setattr(value._pause_cv, "wait", observed_wait)
    return waiting


def finish_twice(tmp_path, registry, graph, *, iterations=3):
    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            results = value.execute_graph(graph)
        assert registry.calls == ["repeat"] * iterations + ["after"]
        assert [(result.tool, result.success) for result in results] == [("repeat", True), ("after", True)]
        record = checkpoint(tmp_path, graph)
        assert dict(record.loop_counters) == {"loop": iterations}
        assert record.frontier.completed == ("after", "loop")
        assert record.frontier.running == record.frontier.ready == ()
        assert record.to_dict()["graph_results"]["loop"]["tool"] == "repeat"


@pytest.mark.parametrize(
    ("iteration", "controls"),
    [(1, ()), (1, ("cancel",)), (1, ("pause",)), (2, ("pause",)), (1, ("cancel", "pause", "pause"))],
)
def test_restart_loop_after_interrupted_recovery(tmp_path, monkeypatch, iteration, controls):
    graph = loop_graph()
    registry = Registry()
    saved = crash_after(tmp_path, registry, graph, iteration)
    events = []
    snapshots = []
    for control in controls:
        # Stop just after the scheduler durably admits the resumed loop to this level.
        def stop_on_admission(stage, _path):
            if stage == "after_replace":
                if control == "pause":
                    value.pause()
                else:
                    value.cancel()

        with graph_run(tmp_path, registry, fault=stop_on_admission) as value, ThreadPoolExecutor(1) as pool:
            value.on_step_finished(events.append)
            value.on_progress(lambda *progress: events.append(progress))
            value.on_all_finished(events.extend)
            waiting = observe_pause(value, monkeypatch)
            future = pool.submit(value.execute_graph, graph)
            if control == "pause":
                try:
                    assert waiting.wait(5)
                    assert checkpoint(tmp_path, graph).frontier.running == ("loop",)
                finally:
                    value.cancel()
            events.extend(future.result(timeout=5))
        assert registry.calls == ["repeat"] * iteration
        snapshots.append(checkpoint(tmp_path, graph))

    finish_twice(tmp_path, registry, graph)
    for record in snapshots:
        assert record.loop_counters == saved.loop_counters
        assert record.graph_results == saved.graph_results
        assert record.frontier.completed == ()
        assert (*record.frontier.running, *record.frontier.ready) == ("loop",)
    assert events == []


@pytest.mark.parametrize("iteration", [1, 3])
def test_cancel_after_durable_iteration_only_commits_a_finished_loop(tmp_path, iteration):
    registry = Registry()
    graph = loop_graph()

    def cancel(stage, _path):
        if stage == "loop_iteration_completed" and len(registry.calls) == iteration:
            value.cancel()

    with graph_run(tmp_path, registry, fault=cancel) as value:
        results = value.execute_graph(graph)
    record = checkpoint(tmp_path, graph)
    assert registry.calls == ["repeat"] * iteration
    assert dict(record.loop_counters) == {"loop": iteration}
    assert record.frontier.completed == (("loop",) if iteration == 3 else ())
    assert (*record.frontier.running, *record.frontier.ready) == (("after",) if iteration == 3 else ("loop",))
    assert [r.tool for r in results] == (["repeat"] if iteration == 3 else [])
    finish_twice(tmp_path, registry, graph)


@pytest.mark.parametrize("legacy", [False, True], ids=["current", "earlier-v2"])
@pytest.mark.parametrize(("iteration", "condition"), [(3, ""), (2, "result.data['visit'] == 2")])
def test_restart_at_limit_or_mid_loop_exit(tmp_path, legacy, iteration, condition):
    class CountingRegistry(Registry):
        def get(self, name, namespace=None):
            spec = super().get(name, namespace)
            execute = spec.execute

            def counted(args, context):
                result = execute(args, context)
                result["data"]["visit"] = len(self.calls)
                return result

            spec.execute = counted
            return spec

    class EarlierV2Writer(CheckpointManager):
        def save_record(self, record):
            results = tuple(pair for pair in record.graph_results if pair[0] != "loop")
            super().save_record(replace(record, graph_results=results))

    graph = loop_graph(condition=condition)
    registry = CountingRegistry()
    writer = EarlierV2Writer if legacy else CheckpointManager
    record = crash_after(tmp_path, registry, graph, iteration, writer=writer)
    assert ("loop" in dict(record.graph_results)) is not legacy
    finish_twice(tmp_path, registry, graph, iterations=iteration)
    assert checkpoint(tmp_path, graph).to_dict()["graph_results"]["loop"]["data"]["visit"] == iteration


@pytest.mark.parametrize("control", ["resume", "cancel", "cancel_last"])
def test_control_between_children_only_commits_a_whole_iteration(tmp_path, monkeypatch, control):
    registry = Registry()
    graph = loop_graph(ActionNode("a", "action", tool="first"), ActionNode("b", "action", tool="last"), limit=1)

    def control_child(_step, tool):
        if control == "cancel_last":
            if tool == "last":
                value.cancel()
        elif tool == "first":
            value.pause()

    with graph_run(tmp_path, registry) as value, ThreadPoolExecutor(1) as pool:
        waiting = observe_pause(value, monkeypatch)
        value.on_step_started(control_child)
        future = pool.submit(value.execute_graph, graph)
        try:
            if control != "cancel_last":
                assert waiting.wait(5)
                assert registry.calls == ["first"]
                assert dict(checkpoint(tmp_path, graph).loop_counters) == {"loop": 0}
                if control == "resume":
                    value.resume()
                else:
                    value.cancel()
            results = future.result(timeout=5)
        finally:
            value.cancel()

    if control != "resume":
        record = checkpoint(tmp_path, graph)
        assert dict(record.loop_counters) == {"loop": 0}
        assert record.frontier.completed == ()
        assert (*record.frontier.running, *record.frontier.ready) == ("loop",)
        assert record.graph_results == ()
        assert registry.calls == ["first"]
        assert results == []

    with graph_run(tmp_path, registry) as resumed:
        results = resumed.execute_graph(graph)
    # A partial iteration may replay its first child. Only full iterations are durable.
    prefix = [] if control == "resume" else ["first"]
    assert registry.calls == [*prefix, "first", "last", "after"]
    assert [r.tool for r in results] == ["last", "after"]
    assert dict(checkpoint(tmp_path, graph).loop_counters) == {"loop": 1}


def test_interrupted_loop_and_completed_parallel_branch_resume_with_all_dependencies(tmp_path):
    graph = loop_graph()
    graph.nodes.extend([
        ActionNode("before", "action", tool="before"),
        ActionNode("other", "action", tool="other"),
        ActionNode("join", "action", tool="join"),
        ActionNode("independent", "action", tool="independent"),
    ])
    graph.edges.extend([
        EdgeSpec("before", "loop"),
        EdgeSpec("before", "other"),
        EdgeSpec("other", "independent"),
        EdgeSpec("loop", "join"),
        EdgeSpec("other", "join"),
    ])
    graph.entry_node = "before"
    registry = Registry()
    sibling_finished = threading.Event()

    def interrupt(stage, _path):
        if stage == "loop_iteration":
            if not sibling_finished.wait(5):
                raise GraphCheckpointFault("parallel branch did not complete")
            value.cancel()

    with graph_run(tmp_path, registry, fault=interrupt) as value:
        value.on_step_finished(lambda result: sibling_finished.set() if result.tool == "other" else None)
        results = value.execute_graph(graph)
    record = checkpoint(tmp_path, graph)
    assert registry.calls == [r.tool for r in results] == ["before", "other"]
    assert set(record.frontier.completed) == {"before", "other"}
    assert set(record.frontier.ready + record.frontier.running) == {"loop", "independent"}
    assert dict(record.loop_counters) == {"loop": 0}

    for _ in range(2):
        with graph_run(tmp_path, registry) as resumed:
            results = resumed.execute_graph(graph)
        assert len(results) == 6 and all(r.success for r in results)
        ordered = [tool for tool in registry.calls[:-2] if tool != "independent"]
        assert ordered == ["before", "other", "repeat", "repeat", "repeat"]
        assert registry.calls.count("independent") == 1
        assert set(registry.calls[-2:]) == {"join", "after"}
        assert set(checkpoint(tmp_path, graph).frontier.completed) == {n.node_id for n in graph.nodes}


def test_empty_frontier_after_predecessor_fault_cannot_admit_join_early(tmp_path):
    graph = loop_graph()
    graph.entry_node = "start"
    graph.nodes.append(ActionNode("start", "action", tool="start"))
    graph.edges.extend([EdgeSpec("start", "loop"), EdgeSpec("start", "after")])
    registry = Registry()

    def crash(stage, _path):
        if stage == "node_completed":
            raise GraphCheckpointFault("before next frontier")

    with graph_run(tmp_path, registry, fault=crash) as first, pytest.raises(GraphCheckpointFault):
        first.execute_graph(graph)
    assert checkpoint(tmp_path, graph).frontier.completed == ("start",)
    admitted = []

    def inspect(stage, _path):
        if stage == "loop_iteration":
            admitted.append(checkpoint(tmp_path, graph).frontier.running)

    with graph_run(tmp_path, registry, fault=inspect) as resumed:
        results = resumed.execute_graph(graph)
    assert admitted == [("loop",)] * 3
    assert registry.calls == ["start", "repeat", "repeat", "repeat", "after"]
    assert len(results) == 3 and all(r.success for r in results)


def test_loop_condition_sees_current_result_and_pauses_before_its_target(tmp_path, monkeypatch):
    graph = loop_graph(
        ActionNode("check", "action", tool="check"),
        ConditionNode("route", "condition", condition="result.success", true_node="yes", false_node="no"),
        limit=1,
    )
    graph.nodes.extend([ActionNode("yes", "action", tool="yes"), ActionNode("no", "action", tool="no")])
    registry = Registry()

    def pause(stage, _path):
        if stage == "branch_decision":
            value.pause()

    with graph_run(tmp_path, registry, fault=pause) as value, ThreadPoolExecutor(1) as pool:
        waiting = observe_pause(value, monkeypatch)
        future = pool.submit(value.execute_graph, graph)
        try:
            assert waiting.wait(5)
            assert registry.calls == ["check"]
            value.resume()
            results = future.result(timeout=5)
        finally:
            value.cancel()
    assert registry.calls == ["check", "yes", "after"]
    assert [r.tool for r in results] == ["yes", "after"]
    assert dict(checkpoint(tmp_path, graph).branch_decisions) == {"route": "yes"}


@pytest.mark.parametrize("error", [GraphCheckpointFault, OSError])
def test_interrupted_child_does_not_commit_a_failed_loop(tmp_path, error):
    graph = loop_graph(
        ActionNode("check", "action", tool="check"),
        ConditionNode("route", "condition", condition="result.success", true_node="yes"),
        limit=1,
    )
    graph.nodes.append(ActionNode("yes", "action", tool="yes"))
    registry = Registry()

    def interrupt(stage, _path):
        if stage == "branch_decision":
            raise error("interrupted during branch")

    with graph_run(tmp_path, registry, fault=interrupt) as value, pytest.raises(error, match="during branch"):
        value.execute_graph(graph)
    record = checkpoint(tmp_path, graph)
    assert dict(record.loop_counters) == {"loop": 0}
    assert record.frontier.running == ("loop",)
    assert record.frontier.completed == ()
    assert record.graph_results == ()
    assert registry.calls == ["check"]
    with graph_run(tmp_path, registry) as resumed:
        assert [r.tool for r in resumed.execute_graph(graph)] == ["yes", "after"]
    assert registry.calls == ["check", "check", "yes", "after"]


def test_routed_loop_exception_cannot_commit_the_routing_node(tmp_path):
    graph = loop_graph()
    graph.entry_node = "route"
    graph.nodes.append(ConditionNode("route", "condition", condition="True", true_node="loop"))
    graph.edges = [EdgeSpec("route", "after")]
    registry = Registry()

    def interrupt(stage, _path):
        if stage == "loop_iteration_completed":
            raise OSError("interrupted inside routed loop")

    with graph_run(tmp_path, registry, fault=interrupt) as value, pytest.raises(OSError, match="routed loop"):
        value.execute_graph(graph)
    record = checkpoint(tmp_path, graph)
    assert record.frontier.running == ("route",)
    assert record.frontier.completed == ()
    assert dict(record.loop_counters) == {"loop": 1}
    with graph_run(tmp_path, registry) as resumed:
        results = resumed.execute_graph(graph)
    assert registry.calls == ["repeat", "repeat", "repeat", "after"]
    assert [r.tool for r in results] == ["after", "repeat"]


def test_interruption_propagates_through_a_containing_loop(tmp_path):
    inner = LoopNode("inner", "loop", sub_nodes=[ActionNode("body", "action", tool="repeat")], max_iterations=2)
    graph = loop_graph(inner, limit=1)
    registry = Registry()

    def stop_inside(stage, _path):
        if stage == "loop_iteration_completed":
            value.cancel()

    with graph_run(tmp_path, registry, fault=stop_inside) as value:
        assert value.execute_graph(graph) == []
    record = checkpoint(tmp_path, graph)
    assert record.frontier.completed == ()
    assert dict(record.loop_counters) == {"loop": 0, "inner": 1}
    with graph_run(tmp_path, registry) as resumed:
        assert [r.tool for r in resumed.execute_graph(graph)] == ["repeat", "after"]
    assert registry.calls == ["repeat", "repeat", "after"]
    assert dict(checkpoint(tmp_path, graph).loop_counters) == {"loop": 1, "inner": 2}


def test_runtime_cancels_paused_graph_without_publishing_loop_completion(tmp_path, monkeypatch):
    graph = loop_graph()
    registry = Registry()
    identity = checkpoint_expectation(graph, Context(), None)
    backend = ThreadBackend()
    tasks = TaskRuntime(id_generator=Ids(), clock=Clock(), backend=backend)
    ref = tasks.submit(JobSpec("graph", "graph:input", identity.input_fingerprint), identity.owner).ref
    finished = []
    outcomes = []

    def pause(stage, _path):
        if stage == "loop_iteration_completed":
            value.pause()

    with graph_run(tmp_path, registry, fault=pause) as value:
        adapter = GraphWorkloadAdapter(value, graph, identity)
        waiting = observe_pause(value, monkeypatch)
        value.on_step_finished(finished.append)
        try:
            tasks.schedule(ref, identity.owner, lambda token: outcomes.append(adapter(token)))
            assert waiting.wait(5)
            assert tasks.get(ref, identity.owner).state is JobState.RUNNING
            tasks.cancel(ref, identity.owner)
            assert backend.join(ref.run_id, timeout=5)
            assert tasks.get(ref, identity.owner).state is JobState.CANCELLED
        finally:
            value.cancel()
            tasks.shutdown()
    assert [(outcome.state, outcome.results) for outcome in outcomes] == [(GraphWorkloadState.CANCELLED, ())]
    assert finished == []
    assert registry.calls == ["repeat"]
    assert checkpoint(tmp_path, graph).frontier.completed == ()
    finish_twice(tmp_path, registry, graph)
