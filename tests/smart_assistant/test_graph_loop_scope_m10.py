# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Iteration identity and recovery for the existing low-level graph dispatcher."""

from __future__ import annotations

import pytest

from tests.smart_assistant.test_graph_checkpoint_runtime import Context, Registry
from tests.smart_assistant.test_graph_loop_recovery import checkpoint, graph_run, loop_graph
from transbridge.application.tasks import CheckpointFrontier, CheckpointRecord
from transbridge.smart_assistant.checkpoint_manager import CheckpointManager
from transbridge.smart_assistant.graph_checkpoint_identity import checkpoint_expectation
from transbridge.smart_assistant.graph_executor import GraphCheckpointFault
from transbridge.smart_assistant.graph_types import (
    ActionNode,
    ConditionNode,
    EdgeSpec,
    GraphSpec,
    HumanConfirmNode,
    LoopNode,
    StepResult,
)


class VisitRegistry(Registry):
    def get(self, name, namespace=None):
        spec = super().get(name, namespace)
        execute = spec.execute

        def counted(args, context):
            result = execute(args, context)
            result["data"]["visit"] = self.calls.count(name)
            return result

        spec.execute = counted
        return spec


def action(name):
    return ActionNode(name, "action", tool=name)


def nested_graph(inner, *, routed, prefix=(), tail=()):
    child = ConditionNode("route", "condition", condition="True", true_node="inner") if routed else inner
    graph = loop_graph(*prefix, child, *tail, limit=2)
    if routed:
        graph.nodes.append(inner)
    return graph


def save_flat_checkpoint(tmp_path, graph, *, counters, results, branches=(), confirmations=(), running="loop"):
    """Write the pre-scope V2 layout without relying on the current execution state's key policy."""
    identity = checkpoint_expectation(graph, Context(), None)
    manager = CheckpointManager(tmp_path)
    manager.save_record(
        CheckpointRecord(
            run_id=identity.run_id,
            owner=identity.owner,
            spec_fingerprint=identity.spec_fingerprint,
            input_fingerprint=identity.input_fingerprint,
            revision=1,
            frontier=CheckpointFrontier(running=(running,)),
            loop_counters=tuple(sorted(counters.items())),
            graph_results=tuple((key, manager.serialize_step_result(results[key])) for key in sorted(results)),
            branch_decisions=branches,
            hitl_results=confirmations,
        )
    )


@pytest.mark.parametrize("restart", [False, True])
def test_current_iteration_selects_its_own_branch_and_reuses_it_on_restart(tmp_path, restart):
    graph = loop_graph(
        action("check"),
        ConditionNode("route", "condition", condition="result.data['visit'] != 2", true_node="yes", false_node="no"),
        limit=2,
    )
    graph.nodes.extend([action("yes"), action("no")])
    registry = VisitRegistry()

    def interrupt(stage, _path):
        if stage == "branch_decision" and registry.calls.count("check") == 2:
            raise GraphCheckpointFault("second decision saved")

    if restart:
        with graph_run(tmp_path, registry, fault=interrupt) as first, pytest.raises(GraphCheckpointFault):
            first.execute_graph(graph)
        assert registry.calls == ["check", "yes", "check"]
        record = checkpoint(tmp_path, graph)
        assert dict(record.loop_counters)["loop"] == 1
        assert record.frontier.running == ("loop",)
        assert "no" in dict(record.branch_decisions).values()

    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            results = value.execute_graph(graph)
        # A partial iteration may replay check. Its third result would choose yes if reevaluated.
        replay = ["check"] if restart else []
        assert registry.calls == ["check", "yes", "check", *replay, "no", "after"]
        assert [r.tool for r in results] == ["no", "after"]
        assert dict(checkpoint(tmp_path, graph).loop_counters)["loop"] == 2


@pytest.mark.parametrize("routed", [False, True], ids=["direct", "via-condition"])
@pytest.mark.parametrize("interruption", ["none", "crash", "cancel"])
def test_inner_progress_belongs_to_one_outer_iteration(tmp_path, routed, interruption):
    inner = LoopNode("inner", "loop", sub_nodes=[action("body")], max_iterations=2)
    graph = nested_graph(inner, routed=routed)
    registry = VisitRegistry()

    def interrupt(stage, _path):
        if stage == "loop_iteration_completed" and len(registry.calls) == 3:
            if interruption == "crash":
                raise GraphCheckpointFault("first inner iteration of second outer iteration")
            first.cancel()

    if interruption != "none":
        with graph_run(tmp_path, registry, fault=interrupt) as first:
            if interruption == "crash":
                with pytest.raises(GraphCheckpointFault):
                    first.execute_graph(graph)
            else:
                assert first.execute_graph(graph) == []
        assert registry.calls == ["body"] * 3
        record = checkpoint(tmp_path, graph)
        assert record.frontier.completed == ()
        assert (*record.frontier.ready, *record.frontier.running) == ("loop",)
        assert dict(record.loop_counters)["loop"] == 1

    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            results = value.execute_graph(graph)
        assert registry.calls == ["body"] * 4 + ["after"]
        assert [r.tool for r in results] == ["body", "after"]
        assert results[0].data["visit"] == 4
        assert dict(checkpoint(tmp_path, graph).loop_counters)["loop"] == 2


def test_previous_inner_exit_does_not_finish_the_next_outer_iteration(tmp_path):
    inner = LoopNode(
        "inner", "loop", sub_nodes=[action("body")], max_iterations=2, exit_condition="result.data['visit'] == 1"
    )
    graph = nested_graph(inner, routed=False)
    registry = VisitRegistry()
    with graph_run(tmp_path, registry) as value:
        results = value.execute_graph(graph)
    assert registry.calls == ["body"] * 3 + ["after"]
    assert results[0].data["visit"] == 3


def test_distinct_parents_can_have_same_local_ids(tmp_path):
    def parent(name):
        body = ActionNode("body", "action", tool=name)
        inner = LoopNode("inner", "loop", sub_nodes=[body], max_iterations=1)
        return LoopNode(name, "loop", sub_nodes=[inner], max_iterations=1)

    graph = GraphSpec("parents", [parent("left"), parent("right")], [EdgeSpec("left", "right")], "left")
    registry = Registry()
    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            results = value.execute_graph(graph)
        assert registry.calls == ["left", "right"]
        assert [r.tool for r in results] == registry.calls


@pytest.mark.parametrize("nested", [False, True])
def test_shared_routing_chain_cannot_reuse_another_parents_approval(tmp_path, nested):
    def parent(name):
        route = ConditionNode(f"enter-{name}", "condition", condition="True", true_node="shared")
        return LoopNode(name, "loop", sub_nodes=[route, action(f"write-{name}")], max_iterations=1)

    confirm = HumanConfirmNode("confirm", "human_confirm")
    target = LoopNode("inner", "loop", sub_nodes=[confirm], max_iterations=1) if nested else confirm
    graph = GraphSpec(
        "shared-target",
        [
            parent("left"),
            parent("right"),
            ConditionNode("shared", "condition", condition="True", true_node="next"),
            ConditionNode("next", "condition", condition="True", true_node=target.node_id),
            target,
        ],
        [EdgeSpec("left", "right")],
        "left",
    )
    registry = Registry()
    prompts = []

    def answer(node_id, *_args):
        prompts.append(node_id)
        value.provide_decision(node_id, "继续" if len(prompts) == 1 else "终止")

    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            value.on_step_requires_confirmation(answer)
            results = value.execute_graph(graph)
        assert prompts == ["confirm", "confirm"]
        assert registry.calls == ["write-left"]
        assert [result.success for result in results] == [True, False]


def test_inner_leading_condition_uses_the_enclosing_iteration_input(tmp_path):
    route = ConditionNode("route", "condition", condition="result.data['visit'] == 1", true_node="yes", false_node="no")
    inner = LoopNode("inner", "loop", sub_nodes=[route], max_iterations=1)
    graph = nested_graph(inner, routed=False, prefix=[action("check")])
    graph.nodes.extend([action("yes"), action("no")])
    registry = VisitRegistry()
    with graph_run(tmp_path, registry) as value:
        value.execute_graph(graph)
    assert registry.calls == ["check", "yes", "check", "no", "after"]


def test_inline_branch_cannot_select_an_explicit_top_level_route_with_the_same_id(tmp_path):
    graph = loop_graph(ConditionNode("route", "condition", condition="True", true_node="inside"), limit=1)
    graph.nodes.extend([
        action("inside"),
        ConditionNode("route", "condition", condition="True", true_node="outside"),
        action("outside"),
    ])
    graph.edges = [EdgeSpec("loop", "route"), EdgeSpec("route", "outside", "conditional"), EdgeSpec("outside", "after")]
    registry = Registry()

    def interrupt(stage, _path):
        if stage == "node_completed" and "route" in checkpoint(tmp_path, graph).frontier.completed:
            raise GraphCheckpointFault("before queued target")

    with graph_run(tmp_path, registry, fault=interrupt) as first, pytest.raises(GraphCheckpointFault):
        first.execute_graph(graph)
    assert registry.calls == ["inside"]
    assert "route" not in dict(checkpoint(tmp_path, graph).graph_results)
    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            value.execute_graph(graph)
        assert registry.calls == ["inside", "outside", "after"]
        assert dict(checkpoint(tmp_path, graph).branch_decisions)["route"] == "outside"


@pytest.mark.parametrize(("stop", "crash_on"), [(True, None), (True, 1), (True, 2), (False, 2)])
def test_confirmation_is_durable_only_for_the_current_iteration(tmp_path, stop, crash_on):
    graph = loop_graph(HumanConfirmNode("confirm", "human_confirm"), action("write"), limit=2)
    registry = Registry()
    prompts = []

    def answer(node_id, *_args):
        prompts.append(node_id)
        value.provide_decision(node_id, "终止" if stop and len(prompts) == 2 else "继续")

    def interrupt(stage, _path):
        if stage == "hitl_result" and len(prompts) == crash_on:
            raise GraphCheckpointFault("decision saved")

    if crash_on:
        with graph_run(tmp_path, registry, fault=interrupt) as value:
            value.on_step_requires_confirmation(answer)
            with pytest.raises(GraphCheckpointFault):
                value.execute_graph(graph)
        assert registry.calls == ["write"] * (crash_on - 1)
        assert dict(checkpoint(tmp_path, graph).loop_counters)["loop"] == crash_on - 1

    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            value.on_step_requires_confirmation(answer)
            results = value.execute_graph(graph)
        assert prompts == ["confirm", "confirm"]
        assert registry.calls == (["write"] if stop else ["write", "write", "after"])
        assert dict(checkpoint(tmp_path, graph).loop_counters)["loop"] == (1 if stop else 2)
        if stop:
            assert results[0].data == {"decision": "终止"}
            assert not results[0].success and not results[1].success
        else:
            assert [r.tool for r in results] == ["write", "after"]


@pytest.mark.parametrize("routed", [False, True], ids=["direct", "via-condition"])
@pytest.mark.parametrize("stop_on", [1, 2])
def test_nested_stop_recovers_before_replaying_either_prefix(tmp_path, routed, stop_on):
    inner = LoopNode(
        "inner",
        "loop",
        sub_nodes=[action("inner-prefix"), HumanConfirmNode("confirm", "human_confirm"), action("write")],
        max_iterations=1,
    )
    graph = nested_graph(inner, routed=routed, prefix=[action("outer-prefix")], tail=[action("tail")])
    registry = Registry()
    prompts = []

    def answer(node_id, *_args):
        prompts.append(node_id)
        value.provide_decision(node_id, "终止" if len(prompts) >= stop_on else "继续")

    def interrupt(stage, _path):
        if stage == "hitl_result" and len(prompts) == stop_on:
            raise GraphCheckpointFault("nested stop saved")

    with graph_run(tmp_path, registry, fault=interrupt) as value:
        value.on_step_requires_confirmation(answer)
        with pytest.raises(GraphCheckpointFault):
            value.execute_graph(graph)
    prefix = ["outer-prefix", "inner-prefix"]
    expected = [*prefix, "write", "tail"] * (stop_on - 1) + prefix
    assert registry.calls == expected
    assert checkpoint(tmp_path, graph).frontier.running == ("loop",)
    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            value.on_step_requires_confirmation(answer)
            results = value.execute_graph(graph)
        assert registry.calls == expected
        assert prompts == ["confirm"] * stop_on
        assert results[0].data == {"decision": "终止"}
        assert not results[0].success and not results[1].success
        assert dict(checkpoint(tmp_path, graph).loop_counters)["loop"] == stop_on - 1


def test_flat_v2_cannot_authorize_or_skip_work_in_a_later_iteration(tmp_path):
    inner = LoopNode("inner", "loop", sub_nodes=[action("body")], max_iterations=2)
    graph = loop_graph(
        action("check"),
        ConditionNode("route", "condition", condition="result.data['old']", true_node="old", false_node="new"),
        HumanConfirmNode("confirm", "human_confirm"),
        inner,
        limit=2,
    )
    graph.nodes.extend([action("old"), action("new")])
    previous = StepResult(1, "body", True, "old body")
    save_flat_checkpoint(
        tmp_path,
        graph,
        counters={"loop": 1, "inner": 2},
        results={"loop": previous, "inner": previous},
        branches=(("route", "old"),),
        confirmations=(("confirm", "继续"),),
    )
    registry = Registry()
    prompts = []

    def answer(node_id, *_args):
        prompts.append(node_id)
        value.provide_decision(node_id, "继续")

    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            value.on_step_requires_confirmation(answer)
            value.execute_graph(graph)
        assert prompts == ["confirm"]
        assert registry.calls == ["check", "new", "body", "body", "after"]


def test_flat_v2_stop_still_blocks_side_effects_after_an_earlier_iteration(tmp_path):
    graph = loop_graph(action("prefix"), HumanConfirmNode("confirm", "human_confirm"), action("write"), limit=2)
    save_flat_checkpoint(
        tmp_path,
        graph,
        counters={"loop": 1},
        results={"write": StepResult(1, "write", True, "done")},
        confirmations=(("confirm", "终止"),),
    )
    registry = Registry()
    prompts = []

    def reject_prompt(node_id, *_args):
        prompts.append(node_id)
        value.cancel()

    with graph_run(tmp_path, registry) as value:
        value.on_step_requires_confirmation(reject_prompt)
        results = value.execute_graph(graph)
    assert registry.calls == prompts == []
    assert results[0].data == {"decision": "终止"}
    assert not results[0].success and not results[1].success
    assert dict(checkpoint(tmp_path, graph).loop_counters)["loop"] == 1


def test_flat_v2_loop_back_does_not_hide_the_last_completed_child(tmp_path):
    graph = loop_graph(action("first"), action("body"), limit=1)
    graph.edges.append(EdgeSpec("body", "first", "loop_back"))
    previous = StepResult(1, "body", True, "saved body")
    save_flat_checkpoint(tmp_path, graph, counters={"loop": 1}, results={"body": previous})
    registry = Registry()
    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            results = value.execute_graph(graph)
        assert registry.calls == ["after"]
        assert results[0] == previous
        assert checkpoint(tmp_path, graph).frontier.completed == ("after", "loop")


def test_flat_v2_first_outer_iteration_resumes_inner_counter_and_child_result(tmp_path):
    inner = LoopNode(
        "inner", "loop", sub_nodes=[action("body")], max_iterations=2, exit_condition="result.data['done']"
    )
    graph = nested_graph(inner, routed=False)
    save_flat_checkpoint(
        tmp_path,
        graph,
        counters={"loop": 0, "inner": 1},
        results={"body": StepResult(1, "body", True, "prior inner exit", data={"done": True})},
    )
    registry = Registry()
    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            results = value.execute_graph(graph)
        assert registry.calls == ["body", "body", "after"]
        assert results[0].message == "ran:body"
        assert dict(checkpoint(tmp_path, graph).loop_counters)["loop"] == 2


@pytest.mark.parametrize("chain", [False, True])
@pytest.mark.parametrize("decision", ["终止", "继续"])
def test_flat_v2_shared_target_only_recovers_a_stop_on_the_saved_path(tmp_path, chain, decision):
    def parent(name):
        route = ConditionNode(f"r{name}", "condition", condition="True", true_node="shared" if chain else "confirm")
        return LoopNode(name, "loop", sub_nodes=[action("prefix"), route, action(f"write-{name}")], max_iterations=1)

    nodes = [parent("left"), parent("right"), HumanConfirmNode("confirm", "human_confirm")]
    branches = (("rleft", "confirm"),)
    if chain:
        nodes.append(ConditionNode("shared", "condition", condition="True", true_node="confirm"))
        branches = (("rleft", "shared"), ("shared", "confirm"))
    graph = GraphSpec("saved-path", nodes, [EdgeSpec("left", "right")], "left")
    save_flat_checkpoint(
        tmp_path,
        graph,
        counters={"left": 0},
        results={},
        branches=branches,
        confirmations=(("confirm", decision),),
        running="left",
    )
    registry = Registry()
    prompts = []

    def stop(node_id, *_args):
        prompts.append(node_id)
        value.provide_decision(node_id, "终止")

    for _ in range(2):
        with graph_run(tmp_path, registry) as value:
            value.on_step_requires_confirmation(stop)
            results = value.execute_graph(graph)
        assert registry.calls == ([] if decision == "终止" else ["prefix"])
        assert prompts == ([] if decision == "终止" else ["confirm"])
        assert results[0].data == {"decision": "终止"}
        assert not any(result.success for result in results)


def test_unrelated_top_level_stop_does_not_override_same_named_loop_confirmation(tmp_path):
    graph = loop_graph(HumanConfirmNode("confirm", "human_confirm"), action("write"), limit=1)
    graph.nodes.extend([action("start"), HumanConfirmNode("confirm", "human_confirm"), action("other")])
    graph.entry_node = "start"
    graph.edges.extend([EdgeSpec("start", "confirm"), EdgeSpec("start", "other"), EdgeSpec("other", "loop")])
    registry = Registry()
    prompts = []

    def answer(node_id, *_args):
        prompts.append(node_id)
        value.provide_decision(node_id, "终止" if len(prompts) == 1 else "继续")

    def interrupt(stage, _path):
        if stage == "loop_iteration":
            raise GraphCheckpointFault("before independent confirmation")

    with graph_run(tmp_path, registry, fault=interrupt) as value:
        value.on_step_requires_confirmation(answer)
        with pytest.raises(GraphCheckpointFault):
            value.execute_graph(graph)
    assert prompts == ["confirm"]
    with graph_run(tmp_path, registry) as value:
        value.on_step_requires_confirmation(answer)
        value.execute_graph(graph)
    assert prompts == ["confirm", "confirm"]
    assert registry.calls == ["start", "other", "write", "after"]
