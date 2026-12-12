# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.smart_assistant.test_graph_checkpoint_runtime import Context, Registry
from tests.smart_assistant.test_graph_loop_recovery import checkpoint, graph_run, observe_pause
from transbridge.smart_assistant.checkpoint_manager import CheckpointManager
from transbridge.smart_assistant.graph_checkpoint_identity import checkpoint_expectation
from transbridge.smart_assistant.graph_execution_state import GraphExecutionState
from transbridge.smart_assistant.graph_executor import GraphCheckpointFault
from transbridge.smart_assistant.graph_types import (
    ActionNode,
    ConditionNode,
    EdgeSpec,
    GraphSpec,
    HumanConfirmNode,
    StepResult,
)


def branch_graph(condition="result.success"):
    return GraphSpec(
        "explicit-branches",
        [
            ActionNode("start", "action", tool="start"),
            ConditionNode("route", "condition", condition=condition, true_node="yes", false_node="no"),
            ActionNode("yes", "action", tool="yes"),
            ActionNode("no", "action", tool="no"),
            ActionNode("join", "action", tool="join"),
        ],
        [
            EdgeSpec("start", "route"),
            EdgeSpec("route", "no", "conditional"),
            EdgeSpec("route", "yes", "conditional"),
            EdgeSpec("yes", "join"),
            EdgeSpec("no", "join"),
        ],
        "start",
    )


class MissingToolRegistry(Registry):
    def __init__(self, missing):
        super().__init__()
        self.missing = missing

    def get(self, name, namespace=None):
        return None if name == self.missing else super().get(name, namespace)


@pytest.mark.parametrize(("expression", "chosen"), [("result.success", "yes"), ("not result.success", "no")])
def test_only_selected_tool_and_join_run_once(tmp_path, expression, chosen):
    graph = branch_graph(expression)
    graph.edges.extend([EdgeSpec("route", chosen, "conditional"), EdgeSpec(chosen, "join")])
    registry = Registry()
    started, finished, final = [], [], []
    with graph_run(tmp_path, registry) as value:
        value.on_step_started(lambda _step, tool: started.append(tool))
        value.on_step_finished(finished.append)
        value.on_all_finished(final.append)
        results = value.execute_graph(graph)

    assert registry.calls == started == ["start", chosen, "join"]
    assert [r.tool for r in results] == registry.calls
    assert finished == results and final == [results]
    saved = checkpoint(tmp_path, graph)
    assert dict(saved.branch_decisions) == {"route": chosen}
    assert set(saved.frontier.completed) == {"start", "route", chosen, "join"}
    assert set(dict(saved.graph_results)) == {"start", chosen, "join"}
    assert saved.frontier.running == saved.frontier.ready == ()


@pytest.mark.parametrize("target", ["no", ""])
def test_one_sided_conditional_edge_never_runs_the_other_target(tmp_path, target):
    graph = branch_graph("False")
    graph.nodes[1].false_node = target
    graph.edges.remove(EdgeSpec("route", "no", "conditional"))
    registry = Registry()
    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            results = value.execute_graph(graph)
        assert registry.calls == (["start", "no", "join"] if target else ["start"])
        assert [r.tool for r in results] == registry.calls


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize(
    ("scenario", "chosen"), [("parallel", "yes"), ("inline", "yes"), ("bad_first", "yes"), ("bad_last", "no")]
)
def test_nested_route_uses_live_predecessor_order_even_after_restart(tmp_path, restart, scenario, chosen):
    graph = branch_graph()
    graph.nodes.extend([
        ConditionNode("outer", "condition", condition="True", true_node="route", false_node="no"),
        ActionNode("bad", "action", tool="bad"),
    ])
    graph.edges.remove(EdgeSpec("start", "route"))
    graph.edges.extend([
        EdgeSpec("start", "outer"),
        EdgeSpec("start", "bad"),
        EdgeSpec("outer", "route", "conditional"),
        EdgeSpec("outer", "no", "conditional"),
    ])
    if scenario == "inline":
        graph.edges = [edge for edge in graph.edges if edge.from_node not in {"route", "yes", "no"}]
        graph.edges.append(EdgeSpec("route", "join"))
    elif scenario == "bad_first":
        graph.edges.insert(0, EdgeSpec("bad", "route"))
    elif scenario == "bad_last":
        graph.edges.append(EdgeSpec("bad", "route"))
    registry = MissingToolRegistry("bad")

    def crash_after_bad(stage, _path):
        if stage == "node_completed" and "bad" in checkpoint(tmp_path, graph).frontier.completed:
            raise GraphCheckpointFault("before nested route")

    if restart:
        with graph_run(tmp_path, registry, fault=crash_after_bad) as first, pytest.raises(GraphCheckpointFault):
            first.execute_graph(graph)
    with graph_run(tmp_path, registry) as value:
        results = value.execute_graph(graph)
    assert registry.calls == ["start", chosen, "join"]
    assert [r.tool for r in results] == ["start", chosen, "join", "bad"]
    assert dict(checkpoint(tmp_path, graph).branch_decisions) == {"outer": "route", "route": chosen}


def test_join_ignores_only_inactive_paths_and_waits_for_ordinary_dependencies(tmp_path):
    graph = branch_graph()
    graph.nodes.extend([
        ConditionNode("nested", "condition", condition="True", true_node="hidden"),
        HumanConfirmNode("hidden", "human_confirm"),
        ActionNode("side", "action", tool="side"),
        ActionNode("slow", "action", tool="slow"),
        ActionNode("end", "action", tool="end"),
    ])
    graph.edges.extend([
        EdgeSpec("no", "nested"),
        EdgeSpec("nested", "hidden", "conditional"),
        EdgeSpec("hidden", "join"),
        EdgeSpec("route", "side"),
        EdgeSpec("side", "slow"),
        EdgeSpec("slow", "join"),
        EdgeSpec("join", "end"),
        EdgeSpec("side", "end"),
        EdgeSpec("end", "start", "loop_back"),
    ])
    registry = Registry()
    prompts = []
    with graph_run(tmp_path, registry) as value:
        value.on_step_requires_confirmation(lambda *args: prompts.append(args))
        value.provide_decision("hidden", "终止")
        results = value.execute_graph(graph)
    assert prompts == []
    assert registry.calls[0] == "start" and sorted(registry.calls[1:3]) == ["side", "yes"]
    assert registry.calls[3:] == ["slow", "join", "end"]
    assert all(r.success for r in results)
    assert dict(checkpoint(tmp_path, graph).branch_decisions) == {"route": "yes"}


@pytest.mark.parametrize("second_choice", ["yes", "no"])
def test_shared_target_waits_for_all_active_routes_and_runs_once(tmp_path, second_choice):
    graph = branch_graph()
    graph.nodes.extend([
        ActionNode("other", "action", tool="other"),
        ConditionNode("later", "condition", condition="True", true_node=second_choice, false_node="yes"),
    ])
    graph.edges.extend([
        EdgeSpec("start", "other"),
        EdgeSpec("other", "later"),
        EdgeSpec("later", "yes", "conditional"),
        EdgeSpec("later", "no", "conditional"),
    ])
    registry = Registry()
    decisions_at_start = []

    def observe_decisions(_step, tool):
        if tool == "yes":
            decisions_at_start.append(dict(checkpoint(tmp_path, graph).branch_decisions))

    with graph_run(tmp_path, registry) as value:
        value.on_step_started(observe_decisions)
        value.execute_graph(graph)
    assert decisions_at_start == [{"route": "yes", "later": second_choice}]
    assert registry.calls[:2] == ["start", "other"]
    assert sorted(registry.calls[2:-1]) == (["yes"] if second_choice == "yes" else ["no", "yes"])
    assert registry.calls[-1] == "join"


@pytest.mark.parametrize("control", ["resume", "cancel"])
def test_pause_after_decision_precedes_target_and_restart_never_replays_it(tmp_path, monkeypatch, control):
    graph = branch_graph()
    registry = Registry()

    def pause(stage, _path):
        if stage == "branch_decision":
            value.pause()

    with graph_run(tmp_path, registry, fault=pause) as value, ThreadPoolExecutor(1) as pool:
        waiting = observe_pause(value, monkeypatch)
        future = pool.submit(value.execute_graph, graph)
        try:
            assert waiting.wait(5)
            assert registry.calls == ["start"]
            assert checkpoint(tmp_path, graph).frontier.ready == ("yes",)
            if control == "resume":
                value.resume()
            else:
                value.cancel()
            results = future.result(timeout=5)
        finally:
            value.cancel()
    assert [r.tool for r in results] == (["start"] if control == "cancel" else ["start", "yes", "join"])
    with graph_run(tmp_path, registry) as resumed:
        resumed.execute_graph(graph)
    assert registry.calls == ["start", "yes", "join"]


@pytest.mark.parametrize("stage", ["branch_decision", "node_completed"])
def test_restart_after_decision_or_target_commit_keeps_the_route(tmp_path, stage):
    graph = branch_graph("not result.success")
    registry = Registry()

    def interrupt(event, _path):
        if event == stage and (stage == "branch_decision" or "no" in checkpoint(tmp_path, graph).frontier.completed):
            raise GraphCheckpointFault("interrupted")

    with graph_run(tmp_path, registry, fault=interrupt) as first, pytest.raises(GraphCheckpointFault):
        first.execute_graph(graph)
    assert registry.calls == (["start"] if stage == "branch_decision" else ["start", "no"])
    for _ in range(2):
        with graph_run(tmp_path, registry) as resumed:
            resumed._condition_evaluator.eval_condition = lambda *_args: pytest.fail("decision evaluated again")
            results = resumed.execute_graph(graph)
        assert registry.calls == ["start", "no", "join"]
        assert [r.tool for r in results] == registry.calls


@pytest.mark.parametrize("pending", [(), ("yes", "no")])
def test_earlier_inline_checkpoint_already_committed_the_selected_tool(tmp_path, pending):
    graph = branch_graph()
    state = GraphExecutionState(CheckpointManager(tmp_path), checkpoint_expectation(graph, Context(), None))
    state.complete_node("start", StepResult(1, "start", True, "start"))
    state.record_branch("route", "yes")
    state.complete_node("route", StepResult(2, "yes", True, "already ran"))
    state.set_frontier(ready=pending)
    registry = Registry()
    for _ in range(2):
        with graph_run(tmp_path, registry) as resumed:
            results = resumed.execute_graph(graph)
        assert registry.calls == ["join"]
        assert [r.tool for r in results] == ["start", "yes", "join"]
        assert results[1].message == "already ran"


def test_old_unselected_result_cannot_block_a_live_join_or_appear_in_results(tmp_path):
    graph = branch_graph()
    graph.nodes[3] = HumanConfirmNode("no", "human_confirm")
    state = GraphExecutionState(CheckpointManager(tmp_path), checkpoint_expectation(graph, Context(), None))
    state.complete_node("start", StepResult(1, "start", True, "start"))
    state.record_branch("route", "yes")
    state.complete_node("route", StepResult(2, "yes", True, "inline"))
    state.complete_node("yes", StepResult(2, "yes", True, "queued"))
    state.complete_node("no", StepResult(3, "human_confirm", False, "stop", data={"decision": "终止"}))
    registry = Registry()
    progress = []
    with graph_run(tmp_path, registry) as value:
        value.on_progress(lambda count, total: progress.append((count, total)))
        results = value.execute_graph(graph)
    assert registry.calls == ["join"]
    assert [r.tool for r in results] == ["start", "yes", "join"]
    assert results[1].message == "queued"
    assert progress[-1][0] == progress[-1][1]


@pytest.mark.parametrize("failure", ["start", "yes"])
def test_tool_failure_can_be_routed_but_failed_selected_action_blocks_join(tmp_path, failure):
    graph = branch_graph()
    registry = MissingToolRegistry(failure)
    with graph_run(tmp_path, registry) as value:
        results = value.execute_graph(graph)
    if failure == "start":
        assert registry.calls == ["no", "join"]
        assert [r.success for r in results] == [False, True, True]
    else:
        assert registry.calls == ["start"]
        assert [r.success for r in results] == [True, False, False]
        assert "未执行" in results[-1].message


def test_saved_termination_on_selected_path_never_prompts_or_routes_again(tmp_path):
    graph = branch_graph()
    graph.nodes[2] = HumanConfirmNode("yes", "human_confirm")
    graph.nodes.extend([
        ConditionNode("recover", "condition", condition="True", true_node="fallback"),
        ActionNode("fallback", "action", tool="fallback"),
    ])
    graph.edges.extend([EdgeSpec("join", "recover"), EdgeSpec("recover", "fallback", "conditional")])
    registry = Registry()
    prompts = []

    def interrupt(event, _path):
        if event == "hitl_result":
            raise GraphCheckpointFault("saved stop")

    for fault in (interrupt, None, None):
        with graph_run(tmp_path, registry, fault=fault) as value:
            value.on_step_requires_confirmation(lambda node_id, *_args: prompts.append(node_id))
            value.provide_decision("yes", "终止")
            if fault:
                with pytest.raises(GraphCheckpointFault):
                    value.execute_graph(graph)
            else:
                results = value.execute_graph(graph)
                assert results[1].data == {"decision": "终止"}
                assert all(not result.success for result in results[1:])
    assert prompts == ["yes"]
    assert registry.calls == ["start"]
    assert dict(checkpoint(tmp_path, graph).branch_decisions) == {"route": "yes"}
    assert "fallback" not in checkpoint(tmp_path, graph).frontier.completed
