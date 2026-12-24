# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""A user may cancel a single identified job, never one guessed by the model."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.smart_assistant.agents.test_agent_task_runtime import _admit, _reserve, setup as request_setup
from transbridge.application.assistant_agents.capabilities import CANCEL_AGENT
from transbridge.application.assistant_requests.control_operations import run_control_call
from transbridge.application.assistant_requests.models import RequestError, RequestItem
from transbridge.application.tasks import JobState

setup = request_setup


@pytest.mark.parametrize("intent", ["explicit", "ambiguous", "other", "forged"])
def test_only_exact_saved_cancellation_can_reach_one_run(setup, intent, monkeypatch):
    service, context, gate, _, manager = setup
    one, two = _reserve(setup, "one"), _reserve(setup, "two")
    _admit(setup, {"one": one, "two": two})
    service.scheduler.release(gate.admission)
    requests = service.requests(service.state(context))
    message = {"ambiguous": "停一个", "other": f"停止调查 {two.run_id}"}.get(intent, f"取消调查 {one.run_id}")
    source = service.accept_input(context, message, selection={})
    request = replace(
        requests[0],
        items=(*requests[0].items, RequestItem("reply", "确认停止")),
        source_message_ids=(*requests[0].source_message_ids, source["message_id"]),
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
