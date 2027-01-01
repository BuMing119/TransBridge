# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""A user may cancel a single identified job, never one guessed by the model."""

from dataclasses import replace
import json
from threading import Event
from types import SimpleNamespace

import pytest

from tests.routing_fixtures import apply_routing_fixture
from tests.smart_assistant.agents.test_agent_task_runtime import _admit, _reserve, setup as request_setup
from transbridge.application.assistant_agents.capabilities import CANCEL_AGENT
from transbridge.application.assistant_agents.models import AgentResult
from transbridge.application.assistant_requests.control_operations import run_control_call
from transbridge.application.assistant_requests.models import RequestError, RequestItem
from transbridge.application.assistant_requests.routing_results import run_routing_call
from transbridge.application.tasks import JobState

setup = request_setup


def _action(run, action, span):
    return {
        "local_id": action,
        "message_id": "input",
        "span": span,
        "action": "RESUME",
        "target_id": "request",
        "expected_revision": 1,
        "investigation": {"run_id": run.run_id, "version": -1, "action": action},
    }


@pytest.mark.parametrize("intent", ["explicit", "ambiguous", "other", "forged", "quoted", "same", "negated"])
def test_only_verified_cancellation_can_reach_one_run(setup, intent, monkeypatch):
    service, context, gate, _, manager = setup
    one, two = _reserve(setup, "one"), _reserve(setup, "two")
    _admit(
        setup,
        {"one": one, "two": two},
        goals={"one": "术语检查", "two": "术语检查" if intent == "same" else "语气检查"},
    )
    service.scheduler.release(gate.admission)
    message = {
        "ambiguous": "停一个",
        "other": "停止语气检查",
        "quoted": "他说“停止术语检查”",
        "negated": "不要停止术语检查",
    }.get(intent, "请停止术语检查")
    service.accept_input(context, message, selection={}, command_id="input")
    batch = service.prepare_batch(context)
    span = [message.index("停止"), message.index("停止") + 6] if intent in {"quoted", "negated"} else [0, len(message)]
    state = apply_routing_fixture(
        service, context, batch.batch_id, {"protocol_version": 1, "directives": [_action(one, "cancel", span)]}
    )
    requests = service.requests(state)
    if intent in {"ambiguous", "other", "same"}:
        receipt = state["batches"][-1]["batch"]["receipts"][0]
        assert receipt["status"] == "clarified" and one.run_id not in receipt["diagnostic"]
    request = replace(
        requests[0],
        items=(*requests[0].items, RequestItem("reply", "确认停止")),
    )
    service.transact(context, lambda state: state.update(requests=[request.to_dict()]))
    service.agent_runtime = SimpleNamespace(tasks=manager.runtime, authorized=lambda *a: True)
    admission = service.scheduler.select_next_turn(
        context.session_id, "view", (request,), allowed_tools=(CANCEL_AGENT,)
    ).admission
    assert admission.ready_item_ids == ("reply",)
    arguments = {"run_id": one.run_id}
    parsed = {"tool_call_id": "cancel", "control": CANCEL_AGENT, "arguments": arguments}
    parent = {
        "role": "assistant",
        "content": "",
        "message_id": "parent",
        "control_turn_id": admission.turn_id,
        "tool_calls": [
            {
                "id": "cancel",
                "name": CANCEL_AGENT,
                "arguments": {"run_id": two.run_id} if intent == "forged" else arguments,
            }
        ],
    }
    calls = []
    original = manager.runtime.cancel

    def stop(ref, *args, **kwargs):
        calls.append(ref.run_id)
        return original(ref, *args, **kwargs)

    monkeypatch.setattr(manager.runtime, "cancel", stop)

    def submit():
        return run_control_call(service, context, admission, parsed, parent)

    try:
        if intent == "forged":
            with pytest.raises(RequestError, match="COMMAND_PAYLOAD_CONFLICT"):
                submit()
        else:
            receipt = submit()
            assert bool(receipt["is_error"]) is (intent != "explicit")
            assert submit() == receipt
        assert calls == ([one.run_id] if intent == "explicit" else [])
        assert manager.runtime.get(two.ref, two.owner).state == JobState.QUEUED
    finally:
        one.discard()
        two.discard()


def _route(setup, message, directives):
    service, context, _, _, _ = setup
    service.accept_input(context, message, selection={}, command_id="input")
    batch = service.prepare_batch(context)
    admission = service.scheduler.acquire_routing(context.session_id, "view")
    proposal = {"protocol_version": 1, "directives": directives}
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
    return json.loads(receipt["content"])


def test_one_message_stops_tone_and_only_sends_terms_excerpt_to_sibling(setup):
    service, context, gate, _, manager = setup
    one, two = _reserve(setup, "one"), _reserve(setup, "two")
    _admit(setup, {"one": one, "two": two}, goals={"one": "语气检查", "two": "术语检查"})
    service.scheduler.release(gate.admission)
    service.agent_runtime = SimpleNamespace(
        tasks=manager.runtime, messaging_enabled=True, enabled=True, authorized=lambda *a: True
    )
    try:
        text = "停掉语气检查，术语补充：大人是敬称"
        result = _route(setup, text, [_action(one, "cancel", [0, 6]), _action(two, "supplement", [7, len(text)])])
        assert result["investigation_messages"][0]["status"] == "queued"
        assert manager.runtime.get(one.ref, one.owner).state == JobState.CANCELLED
        assert manager.runtime.get(two.ref, two.owner).state == JobState.QUEUED
        state = service.state(context)
        assert state["agent_messages"][two.run_id]["sources"] == ["input"]
        assert one.run_id not in state["agent_messages"]
        assert not service.requests(state)[0].terminal
    finally:
        one.discard()
        two.discard()


def test_bare_continue_resumes_only_single_paused_check_once(setup):
    from transbridge.application.assistant_requests.task_controls import request_task_control

    service, context, gate, _, manager = setup
    task = _reserve(setup, "only")
    _admit(setup, {"only": task})
    service.scheduler.release(gate.admission)
    service.agent_runtime = SimpleNamespace(tasks=manager.runtime, enabled=True, authorized=lambda *a: True)
    release, done = Event(), Event()

    def work(token):
        assert release.wait(10)
        return AgentResult("completed")

    task.start(work, lambda *_: done.set())
    try:
        request_task_control(service, manager.runtime)(task.ref, task.owner, "pause")
        _route(setup, "继续", [_action(task, "resume", [0, 2])])
        assert manager.runtime.get(task.ref, task.owner).state == JobState.RUNNING
        assert not service.state(context)["agent_controls"][task.run_id]["paused"]
    finally:
        release.set()
    assert done.wait(5)


def test_stale_first_signal_does_not_drop_the_second_or_replay_either(setup):
    service, context, gate, _, manager = setup
    one, two = _reserve(setup, "one"), _reserve(setup, "two")
    _admit(setup, {"one": one, "two": two}, goals={"one": "语气检查", "two": "术语检查"})
    service.scheduler.release(gate.admission)
    service.agent_runtime = SimpleNamespace(tasks=manager.runtime, enabled=True, authorized=lambda *a: True)
    one.cancel()
    try:
        _route(
            setup,
            "停止语气检查，停止术语检查",
            [
                _action(one, "cancel", [0, 6]),
                dict(_action(two, "cancel", [7, 13]), local_id="second"),
            ],
        )
        controls = service.state(context)["agent_controls"]
        assert controls[one.run_id] == {"unconfirmed": "cancel"}
        assert controls[two.run_id] == {"cancelled": True, "paused": False}
        assert manager.runtime.get(two.ref, two.owner).state == JobState.CANCELLED
    finally:
        one.discard()
        two.discard()


def test_crash_after_routing_does_not_replay_pending_control_on_restart(setup, monkeypatch):
    from transbridge.application.assistant_requests import agent_cancellation
    from transbridge.application.assistant_requests.management import recover_session_requests

    service, context, gate, _, manager = setup
    task = _reserve(setup, "only")
    _admit(setup, {"only": task}, goals={"only": "语气检查"})
    service.scheduler.release(gate.admission)
    service.agent_runtime = SimpleNamespace(tasks=manager.runtime, enabled=True, authorized=lambda *a: True)

    def interrupt(*args, **kwargs):
        raise RuntimeError("interrupted")

    monkeypatch.setattr(agent_cancellation, "control_investigation", interrupt)
    try:
        with pytest.raises(RuntimeError, match="interrupted"):
            _route(setup, "停止语气检查", [_action(task, "cancel", [0, 6])])
        before = service.state(context)
        assert before["agent_controls"][task.run_id]["pending"]["action"] == "cancel"
        after = recover_session_requests(before, live_job_ids=(task.job_id,))
        assert after["agent_controls"][task.run_id] == {"unconfirmed": "cancel"}
        assert recover_session_requests(after, live_job_ids=(task.job_id,)) == after
        assert manager.runtime.get(task.ref, task.owner).state == JobState.QUEUED
    finally:
        task.discard()
