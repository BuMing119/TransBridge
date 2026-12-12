# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from __future__ import annotations

import pytest

from tests.smart_assistant.test_graph_checkpoint_runtime import Context, Registry
from tests.smart_assistant.test_graph_loop_recovery import checkpoint, graph_run, loop_graph
from transbridge.smart_assistant.checkpoint_manager import CheckpointManager
from transbridge.smart_assistant.graph_checkpoint_identity import checkpoint_expectation
from transbridge.smart_assistant.graph_execution_state import GraphExecutionState
from transbridge.smart_assistant.graph_executor import GraphCheckpointFault
from transbridge.smart_assistant.graph_types import (
    ActionNode,
    ConditionNode,
    EdgeSpec,
    HumanConfirmNode,
    LoopNode,
    StepResult,
)


def confirmation_loop():
    return loop_graph(
        HumanConfirmNode("confirm", "human_confirm", prompt="继续执行？"),
        ActionNode("body", "action", tool="write"),
        limit=2,
    )


@pytest.mark.parametrize("scenario", ["direct", "crash", "crash_after_routed_confirmation"])
def test_terminate_stops_loop_and_dependent_action_even_on_resume(tmp_path, scenario):
    graph = confirmation_loop()
    registry = Registry()
    prompts = []
    started = []

    def terminate(node_id, _prompt, _choices):
        prompts.append(node_id)
        value.provide_decision(node_id, "终止")

    def interrupt(stage, _path):
        if stage == "hitl_result":
            raise GraphCheckpointFault("decision saved")

    if scenario != "direct":
        body = graph.nodes[0].sub_nodes
        if scenario == "crash_after_routed_confirmation":
            graph.nodes.append(body.pop(0))
            body.insert(0, ConditionNode("route", "condition", condition="True", true_node="confirm"))
        body.insert(0, ActionNode("prefix", "action", tool="prefix"))
        with graph_run(tmp_path, registry, fault=interrupt) as value:
            value.on_step_requires_confirmation(terminate)
            with pytest.raises(GraphCheckpointFault, match="decision saved"):
                value.execute_graph(graph)
        assert checkpoint(tmp_path, graph).frontier.running == ("loop",)
        assert registry.calls == ["prefix"]

    for _ in range(2):
        finished = []
        with graph_run(tmp_path, registry) as value:
            value.on_step_requires_confirmation(terminate)
            value.on_step_started(lambda _step, tool: started.append(tool))
            value.on_all_finished(finished.append)
            results = value.execute_graph(graph)
        assert registry.calls == ([] if scenario == "direct" else ["prefix"])
        assert started == []
        assert prompts == ["confirm"]
        assert finished == [results]
        failure, skipped = results
        assert not failure.success and failure.tool == "human_confirm"
        assert failure.data == {"decision": "终止"}
        assert not skipped.success and skipped.tool == "after" and "未执行" in skipped.message
        record = checkpoint(tmp_path, graph)
        assert dict(record.loop_counters) == {"loop": 0}
        assert record.frontier.completed == ("after", "loop")
        assert record.frontier.ready == record.frontier.running == ()


@pytest.mark.parametrize("predecessor", ["loop", "after"])
def test_termination_blocks_successor_controls_including_indirect_dependencies(tmp_path, predecessor):
    graph = confirmation_loop()
    graph.nodes.extend([
        ConditionNode("route", "condition", condition="True", true_node="fallback"),
        ActionNode("fallback", "action", tool="fallback"),
        HumanConfirmNode("prompt", "human_confirm"),
        LoopNode("again", "loop", sub_nodes=[ActionNode("extra", "action", tool="extra")], max_iterations=1),
    ])
    graph.edges.extend(EdgeSpec(predecessor, target) for target in ("route", "prompt", "again"))
    registry = Registry()
    prompts = []

    def decide(node_id, *_args):
        prompts.append(node_id)
        value.provide_decision(node_id, "终止" if node_id == "confirm" else "继续")

    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            value.on_step_requires_confirmation(decide)
            results = value.execute_graph(graph)
        assert prompts == ["confirm"]
        assert registry.calls == []
        assert results and all(not result.success for result in results)
        record = checkpoint(tmp_path, graph)
        assert record.branch_decisions == ()
        assert dict(record.loop_counters) == {"loop": 0}


def test_termination_does_not_cancel_an_independent_path(tmp_path):
    graph = confirmation_loop()
    graph.entry_node = "start"
    graph.nodes.extend([
        ActionNode("start", "action", tool="__builtin__noop"),
        ActionNode("other", "action", tool="other"),
        ActionNode("independent", "action", tool="independent"),
    ])
    graph.edges.extend([EdgeSpec("start", "loop"), EdgeSpec("start", "other"), EdgeSpec("other", "independent")])
    registry = Registry()
    with graph_run(tmp_path, registry) as value:
        value.on_step_requires_confirmation(lambda node_id, *_args: value.provide_decision(node_id, "终止"))
        results = value.execute_graph(graph)
    assert registry.calls == ["other", "independent"]
    assert not results[0].success and not results[1].success
    assert all(result.success for result in results[2:])


@pytest.mark.parametrize(("fail_on", "has_tail"), [(1, True), (1, False), (2, True)])
def test_tool_failure_preserves_cause_and_only_prior_complete_iterations(tmp_path, fail_on, has_tail):
    class FailingRegistry(Registry):
        def get(self, name, namespace=None):
            spec = super().get(name, namespace)
            execute = spec.execute

            def run(args, context):
                result = execute(args, context)
                if name == "check" and self.calls.count(name) == fail_on:
                    return {"success": False, "message": "校验失败", "data": {"attempt": fail_on}}
                return result

            spec.execute = run
            return spec

    body = [ActionNode("check", "action", tool="check", retry=False)]
    if has_tail:
        body.append(ActionNode("body", "action", tool="write"))
    graph = loop_graph(*body, limit=2)
    registry = FailingRegistry()
    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            results = value.execute_graph(graph)
        assert registry.calls == [node.tool for node in body] * (fail_on - 1) + ["check"]
        failure, skipped = results
        assert not failure.success and failure.tool == "check"
        assert failure.message == "校验失败" and failure.data == {"attempt": fail_on}
        assert not skipped.success and "未执行" in skipped.message
        record = checkpoint(tmp_path, graph)
        assert dict(record.loop_counters) == {"loop": fail_on - 1}
        assert not record.to_dict()["graph_results"]["loop"]["success"]


def test_resume_does_not_overwrite_a_failure_saved_by_an_earlier_executor(tmp_path):
    graph = loop_graph(limit=2)
    registry = Registry()
    # Earlier executors could save a failed last child as a full iteration before a crash.
    state = GraphExecutionState(CheckpointManager(tmp_path), checkpoint_expectation(graph, Context(), None))
    state.set_frontier(running=["loop"])
    failure = StepResult(1, "repeat", False, "校验失败")
    state.complete_iteration("loop", 1, {"body": failure})

    with graph_run(tmp_path, registry) as resumed:
        results = resumed.execute_graph(graph)
    assert registry.calls == []
    assert results[0] == failure
    assert not results[1].success and "未执行" in results[1].message


def test_tool_failure_still_allows_explicit_recovery_condition(tmp_path):
    class MissingToolRegistry(Registry):
        def get(self, name, namespace=None):
            return None if name == "missing" else super().get(name, namespace)

    graph = loop_graph(ActionNode("check", "action", tool="missing"), limit=2)
    graph.nodes.append(ConditionNode("recover", "condition", condition="not result.success", true_node="after"))
    graph.edges = [EdgeSpec("loop", "recover")]
    registry = MissingToolRegistry()
    with graph_run(tmp_path, registry) as value:
        results = value.execute_graph(graph)
    assert registry.calls == ["after"]
    assert not results[0].success and results[0].tool == "missing"


def test_cancel_during_confirmation_leaves_loop_resumable(tmp_path):
    graph = confirmation_loop()
    registry = Registry()
    with graph_run(tmp_path, registry) as value:
        value.on_step_requires_confirmation(lambda *_args: value.cancel())
        assert value.execute_graph(graph) == []
    record = checkpoint(tmp_path, graph)
    assert registry.calls == []
    assert record.frontier.ready == ("loop",)
    assert record.frontier.completed == record.hitl_results == ()

    with graph_run(tmp_path, registry) as resumed:
        resumed.on_step_requires_confirmation(lambda node_id, *_args: resumed.provide_decision(node_id, "继续"))
        results = resumed.execute_graph(graph)
    assert registry.calls == ["write", "write", "after"]
    assert [(result.tool, result.success) for result in results] == [("write", True), ("after", True)]
