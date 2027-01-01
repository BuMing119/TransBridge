# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Native control receipts, real task jobs and guarded private model contexts."""

from dataclasses import replace
import json
from types import SimpleNamespace

import pytest

from tests.conftest import make_entry
from tests.routing_fixtures import apply_routing_fixture
from tests.smart_assistant.agents.test_agent_loop import Script, call, invoke
from tests.smart_assistant.agents.test_agent_task_runtime import _admit, _reserve, setup as request_setup
from transbridge.application.assistant_agents.capabilities import SEND_MESSAGE
from transbridge.application.assistant_agents.models import AgentRun, AgentTask
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.assistant_context.protocol import protocol_groups
from transbridge.application.assistant_requests.agent_messages import AgentInbox, message_sources
from transbridge.application.assistant_requests.agent_recovery import stage_agent_result
from transbridge.application.assistant_requests.agent_usage import AgentUsage
from transbridge.application.assistant_requests.control_operations import run_control_call
from transbridge.application.assistant_requests.management import recover_session_requests
from transbridge.application.assistant_requests.models import RequestError, RequestItem
from transbridge.smart_assistant.context_budget import ContextBudget
from transbridge.smart_assistant.tools.entry_queries import ScopedQueries

setup = request_setup


@pytest.mark.parametrize("case", ["ok", "stopped", "foreign", "disabled"])
def test_targeted_supplement_when_no_other_item_is_ready(setup, case):
    from transbridge.application.assistant_requests.routing_results import run_routing_call
    from transbridge.application.assistant_requests.scheduler import ready_item_ids
    from transbridge.smart_assistant.request_router import routing_messages

    service, context, gate, _, manager = setup
    task = _reserve(setup, "only")
    _admit(setup, {"only": task})
    service.scheduler.release(gate.admission)
    service.agent_runtime = SimpleNamespace(
        tasks=manager.runtime, messaging_enabled=case != "disabled", enabled=True, authorized=lambda *a: True
    )
    (request,) = service.requests(service.state(context))
    assert not ready_item_ids(request)
    run = "other" if case == "foreign" else task.run_id
    text = "前文用词参考"
    service.accept_input(context, text, command_id="more", selection={})
    batch = service.prepare_batch(context)
    messages = routing_messages(batch, (request,), messaging_enabled=service.agent_runtime.messaging_enabled)
    target = json.loads(messages[-1]["content"])["requests"][0]["investigations"][0]
    assert ("supplement" in target["actions"]) == (case != "disabled")
    if case == "stopped":
        task.cancel()
    admission = service.scheduler.acquire_routing(context.session_id, "view")
    proposal = {
        "protocol_version": 1,
        "directives": [
            {
                "local_id": "d",
                "message_id": "more",
                "span": [0, len(text)],
                "action": "RESUME",
                "target_id": "request",
                "expected_revision": 1,
                "investigation": {"action": "supplement", "run_id": run, "version": target["version"]},
            }
        ],
    }
    parsed = {"tool_call_id": "route", "control": "submit_request_routing", "arguments": proposal}
    parent = {
        "role": "assistant",
        "content": "",
        "message_id": "parent",
        "control_turn_id": admission.turn_id,
        "control_batch_id": batch.batch_id,
        "tool_calls": [{"id": "route", "name": "submit_request_routing", "arguments": proposal}],
    }

    def apply():
        return run_routing_call(service, context, admission, batch.batch_id, parsed, parent, cancelled=lambda: False)

    receipt = apply()
    assert not receipt["is_error"] and apply() == receipt
    deliveries = json.loads(receipt["content"]).get("investigation_messages", [])
    state = service.state(context)
    if case == "ok":
        assert deliveries[0]["status"] == "queued"
        assert state["agent_messages"][run]["sources"] == ["more"]
        spec = AgentTask("investigate", ("write",), ("read_entries",))
        child = AgentRun("request", 1, "only", run, spec, frozenset(spec.tools))
        assert AgentInbox(service, context, child).pending() == [
            {"source_message_id": "more", "excerpts": ["前文用词参考"]}
        ]
    else:
        assert not state.get("agent_messages")
        if case == "foreign":
            assert not deliveries
            assert json.loads(receipt["content"])["receipts"][0]["status"] == "clarified"
        else:
            assert deliveries[0]["status"] == "undelivered"
            assert deliveries[0]["goal"] == "investigate"


@pytest.fixture
def case(setup):
    service, context, gate, _, manager = setup
    one, two = _reserve(setup, "one"), _reserve(setup, "two")
    _admit(setup, {"one": one, "two": two}, goals={"one": "术语检查", "two": "语气检查"})
    service.scheduler.release(gate.admission)
    service.agent_runtime = SimpleNamespace(
        tasks=manager.runtime, messaging_enabled=True, enabled=True, authorized=lambda *a: True
    )
    text = "术语参考。其他请求的原文"
    service.accept_input(
        context,
        text,
        command_id="more",
        selection={},
        attachments=[{"name": "unrelated", "format": "txt", "content": "other attachment"}],
    )
    batch = service.prepare_batch(context)
    proposal = {
        "protocol_version": 1,
        "directives": [
            {
                "local_id": "d1",
                "investigation": {"action": "supplement", "run_id": one.run_id, "version": -1},
                "message_id": "more",
                "span": [0, 5],
                "action": "RESUME",
                "target_id": "request",
                "expected_revision": 1,
            },
            {
                "local_id": "d2",
                "message_id": "more",
                "span": [5, len(text)],
                "action": "CREATE",
                "goal": "other",
                "items": [{"item_id": "other", "description": "other"}],
            },
        ],
    }
    state = apply_routing_fixture(service, context, batch.batch_id, proposal)
    request = service.requests(state)[0]
    request = replace(request, items=(*request.items, RequestItem("reply", "补充材料")))

    def add_ready_item(state):
        state["requests"][0] = request.to_dict()

    service.transact(context, add_ready_item)
    admission = service.scheduler.select_next_turn(
        context.session_id, "view", (request,), allowed_tools=(SEND_MESSAGE,)
    ).admission
    assert admission.ready_item_ids == ("reply",)
    original = request.source_message_ids[0]
    assert message_sources(request, state) == ["more"]

    def send(identity="send", source="more", *, target=one.run_id, cancelled=None, **extra):
        arguments = {"run_id": target, "source_message_id": source, **extra}
        parsed = {"tool_call_id": identity, "control": SEND_MESSAGE, "arguments": arguments}
        parent = {
            "role": "assistant",
            "content": "",
            "message_id": "parent-" + identity,
            "control_turn_id": admission.turn_id,
            "tool_calls": [{"id": identity, "name": SEND_MESSAGE, "arguments": arguments}],
        }
        return run_control_call(service, context, admission, parsed, parent, cancelled=cancelled)

    task = AgentTask("术语检查", ("write",), ("read_entries",))
    run = AgentRun("request", 1, "one", one.run_id, task, frozenset(task.tools))
    sibling = replace(run, dispatch_id="two", run_id=two.run_id)
    try:
        yield SimpleNamespace(
            service=service,
            context=context,
            job=one,
            send=send,
            run=run,
            original=original,
            state=lambda: service.state(context),
            inbox=AgentInbox(service, context, run),
            sibling=AgentInbox(service, context, sibling),
            sibling_id=sibling.run_id,
            usage=AgentUsage(service, context, run),
        )
    finally:
        one.discard()
        two.discard()


def test_same_receipt_and_distinct_call_ids_do_not_duplicate_or_cross_runs(case):
    receipt = case.send()
    assert not receipt["is_error"]
    assert case.send() == receipt
    assert json.loads(case.send("retry")["content"])["sequence"] == 1
    assert case.send("next", case.original)["is_error"]
    assert case.send("wrong", target=case.sibling_id)["is_error"]
    assert case.sibling.pending() == []
    assert case.inbox.pending() == [
        {"source_message_id": "more", "excerpts": ["术语参考。"]},
    ]
    assert not case.inbox.close_if_empty()
    assert "术语参考" not in str(case.state()["agent_messages"])
    with pytest.raises(RequestError, match="REQUEST_SCOPE_MISMATCH"):
        case.inbox.confirm_delivery("not-an-attempt", case.inbox.pending())


def test_abort_between_enqueue_and_receipt_rolls_back_both(case):
    probes = iter((False, True))
    receipt = case.send(cancelled=lambda: next(probes))
    assert receipt["is_error"]
    assert case.send() == receipt
    assert case.inbox.pending() == []
    assert "agent_messages" not in case.state()


def test_terminal_before_next_safe_point_keeps_explicit_undelivered_record(case):
    receipt = case.send()
    assert json.loads(receipt["content"])["status"] == "queued"
    case.job.cancel()
    snapshot = case.service.agent_runtime.tasks.get(case.job.ref, case.job.owner)
    assert stage_agent_result(case.service, case.context, case.run, snapshot, None)
    box = case.state()["agent_messages"][case.run.run_id]
    assert box["closed"] and not box["deliveries"]
    assert box["undelivered"] == {"more": "cancelled"}
    assert case.send() == receipt
    assert case.send("different")["is_error"]


def test_restart_seals_only_messages_without_a_live_worker(case):
    assert not case.send()["is_error"]
    state = case.state()
    live = recover_session_requests(state, live_job_ids=(case.job.job_id,))
    assert live["agent_messages"] == state["agent_messages"]
    orphan = recover_session_requests(state)
    box = orphan["agent_messages"][case.run.run_id]
    assert box["closed"] and not box["deliveries"]
    assert box["undelivered"] == {"more": "interrupted"}
    assert recover_session_requests(orphan)["agent_messages"] == orphan["agent_messages"]


def test_overlapping_request_spans_never_disclose_shared_material(case):
    def overlap(state):
        first = state["batches"][-1]["batch"]["proposal"]["directives"][0]
        first["span"] = [0, 7]

    state = case.service.transact(case.context, overlap)
    assert "more" not in message_sources(case.service.requests(state)[0], state)
    assert case.send()["is_error"]
    assert not case.inbox.pending()


def test_revision_invalidates_previous_supplements(case):
    assert not case.send()["is_error"]
    case.service.command(case.context, "request", "amend", 1, source_message_id="more", goal="new goal")
    state = case.state()
    request = case.service.requests(state)[0]
    assert message_sources(request, state) == []
    with pytest.raises(RequestError):
        case.inbox.pending()
    assert case.send("later")["is_error"]


@pytest.mark.parametrize(
    "reason",
    ["disabled", "revoked", "unknown", "wrong-run", "goal", "cancelled", "terminal", "scope", "closed", "aborted"],
)
def test_failed_calls_never_deliver_or_create_authority(case, reason):
    kwargs = {}
    if reason == "disabled":
        case.service.agent_runtime.messaging_enabled = False
    if reason == "revoked":
        case.service.agent_runtime.authorized = lambda *a: False
    if reason == "unknown":
        kwargs["source"] = "unknown"
    if reason == "wrong-run":
        kwargs["target"] = "wrong-run"
    if reason == "goal":
        kwargs["goal"] = "change the selection"
    if reason == "cancelled":
        case.service.transact(case.context, lambda s: s.update(agent_controls={case.run.run_id: {"cancelled": True}}))
    if reason == "terminal":
        case.job.cancel()
    if reason == "scope":
        case.service.transact(case.context, lambda s: s["ingress"][-1]["context"].update(project_id="foreign"))
    if reason == "closed":
        assert case.inbox.close_if_empty()
    if reason == "aborted":
        kwargs["cancelled"] = lambda: True
    receipt = case.send(**kwargs)
    assert receipt["is_error"]
    assert case.send(**kwargs) == receipt
    assert not case.state().get("agent_messages", {}).get(case.run.run_id, {}).get("sources")


def _reader(case):
    row = make_entry(original="A", translation="甲")
    scope = AgentScope(
        source_id="source", version="v1", keys=(row.identity,), read_batch=lambda keys: [row], current=lambda: True
    )
    return row.identity.serialize(), ScopedQueries(
        scope, request_id=case.run.request_id, revision=1, dispatch_id=case.run.dispatch_id, run_id=case.run.run_id
    )


def test_during_finish_new_material_wins_one_safe_point_and_is_charged_once(case):
    key, reader = _reader(case)
    seen = []
    ids = []

    def respond(messages):
        protocol_groups(messages)
        task = json.loads(messages[1]["content"])
        seen.append(task)
        if len(seen) == 1:
            return call("read_entries", {"entry_keys": [key]})
        if len(seen) == 2:
            ids.append(json.loads(messages[-1]["content"])["entries"][0]["evidence_id"])
            assert not case.send()["is_error"]
        return call(
            "finish_agent", {"findings": [{"reason": "valid", "evidence_ids": ids}], "gaps": []}, f"finish{len(seen)}"
        )

    client = Script(respond)
    result = invoke(
        case.run,
        reader,
        client,
        accounting=case.usage,
        inbox=case.inbox,
        resume_material={"run_id": "prior", "summary": "untrusted"},
        window=ContextBudget(output_reserve=200),
    )
    assert result.status == "completed", result.gaps
    assert len(seen) == 3
    assert all(t["goal"] == "术语检查" and t["previous_result"]["run_id"] == "prior" for t in seen)
    assert [t.get("supplements") for t in seen] == [
        None,
        None,
        [{"source_message_id": "more", "excerpts": ["术语参考。"]}],
    ]
    assert case.inbox.pending() == []
    assert "其他请求" not in str(client.sent) and "other attachment" not in str(client.sent)
    state = case.state()
    box = state["agent_messages"][case.run.run_id]
    assert box["closed"] and set(box["deliveries"]) == {"more"}
    assert len(state["agent_usage"]) == 3
    assert state["agent_usage"][box["deliveries"]["more"]]["run_id"] == case.run.run_id
    assert case.send("after-close", case.original)["is_error"]


def test_cancel_after_queue_before_model_or_budget_cutoff_never_acknowledges_delivery(case):
    assert not case.send()["is_error"]
    key, reader = _reader(case)
    client = Script(lambda messages: call("read_entries", {"entry_keys": [key]}))
    result = invoke(case.run, reader, client, inbox=case.inbox, accounting=case.usage, window=ContextBudget(1))
    assert result.status == "failed" and not client.sent
    assert len(case.inbox.pending()) == 1
    case.service.transact(case.context, lambda s: s.update(agent_controls={case.run.run_id: {"cancelled": True}}))
    with pytest.raises(RequestError, match="TURN_LEASE_STALE"):
        case.inbox.pending()
    assert not case.state()["agent_messages"][case.run.run_id]["deliveries"]
