# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from copy import deepcopy
from types import SimpleNamespace

import pytest

from tests.application.assistant_requests.test_control_results import _results, _setup
from tests.application.assistant_requests.test_request_repository import _snapshot
from transbridge.application.assistant_agents.capabilities import DELEGATE
from transbridge.application.assistant_agents.models import AgentRun
from transbridge.application.assistant_requests.agent_delegation import admit_delegation, stage_delegation
from transbridge.application.assistant_requests.control_operations import recover_control_calls
from transbridge.application.assistant_requests.models import ExecutionDispatch, RequestError
from transbridge.application.assistant_requests.recovery import recover_request
from transbridge.application.assistant_requests.scheduler import ready_item_ids
from transbridge.infra.llm_tool_calling import LlmToolCall, LlmToolProtocolError, LlmTurn
from transbridge.smart_assistant.conversation_manager import ConversationManager
from transbridge.smart_assistant.native_tools import build_native_tool_definitions, turn_to_parsed_response

pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]


def setup(composed):
    service, context, admission = _setup(composed, name=DELEGATE, persist=False)
    tasks = [{"goal": goal, "item_ids": ["answer"], "tools": ["read_entries"]} for goal in ("terms", "voice")]
    manager = ConversationManager()
    manager.add_assistant_turn(LlmTurn(tool_calls=(LlmToolCall("call", DELEGATE, {"tasks": tasks}),)))
    parent = manager.reserve_control_call("call", admission.turn_id)
    assert not manager.get_transcript() and not manager.to_dict()["message_ids"]
    return service, context, admission, parent


class Runtime:
    def __init__(self, fail_at=None):
        self.reserved = []
        self.started = []
        self.discarded = []
        self.fail_at = fail_at

    def validate_batch(self, request, tasks):
        assert len(tasks) == 2

    def reserve(self, request, task, identity):
        if len(self.reserved) == self.fail_at:
            raise ValueError("unavailable")
        self.reserved.append(identity)
        return SimpleNamespace(
            job_id="job" + identity,
            scope_ref="scope",
            run=AgentRun(request.request_id, request.revision, identity, "run" + identity, task, frozenset(task.tools)),
            discard=lambda: self.discarded.append(identity),
            start=lambda: self.started.append(identity),
        )


def test_durable_atomic_batch_replay_and_restart(composed):
    service, context, admission, parent = setup(composed)
    runtime = Runtime()
    receipt = admit_delegation(service, context, admission, parent, runtime)
    assert not receipt["is_error"]
    assert runtime.started == runtime.reserved and len(runtime.started) == 2
    state = service.state(context)
    assert state["delegation_format"] == 1 and "pending_delegation" not in state
    (request,) = service.requests(state)
    assert not request.effects and not ready_item_ids(request)
    assert [d.delegation.goal for d in request.dispatches] == ["terms", "voice"]
    assert _snapshot(composed[0], context).to_dto().envelope.schema_version == 6
    service.scheduler.release(admission)
    assert admit_delegation(service, context, admission, parent, runtime) == receipt
    assert len(runtime.started) == 2 and len(_results(composed)) == 1
    assert not recover_control_calls(service, context)
    assert all(d.status == "interrupted" for d in recover_request(request).dispatches)
    assert not ready_item_ids(recover_request(request))
    live = recover_request(request, live_job_ids=frozenset(d.job_id for d in request.dispatches))
    assert not live.pause_reasons and live.lease_epoch == request.lease_epoch
    assert all(d.status == "running" for d in live.dispatches)
    changed = deepcopy(parent)
    changed["tool_calls"][0]["arguments"]["tasks"][0]["goal"] = "changed"
    with pytest.raises(RequestError, match="COMMAND_PAYLOAD_CONFLICT"):
        admit_delegation(service, context, admission, changed, runtime)


@pytest.mark.parametrize(
    "extra", [{"owner_id": "fake"}, {"path": "hidden"}, {"item_ids": []}, {"tools": ["set_filters"]}]
)
def test_invalid_batch_never_reserves_or_upgrades(composed, extra):
    service, context, admission, parent = setup(composed)
    parent["tool_calls"][0]["arguments"]["tasks"][1].update(extra)
    runtime = Runtime()
    receipt = admit_delegation(service, context, admission, parent, runtime)
    assert receipt["is_error"] and not runtime.reserved
    assert "delegation_format" not in service.state(context)
    assert _results(composed) == [receipt]


def test_half_reserved_batch_rolled_back(composed):
    args = setup(composed)
    runtime = Runtime(fail_at=1)
    assert admit_delegation(*args, runtime)["is_error"]
    assert not runtime.started and len(runtime.reserved) == 1 and runtime.reserved == runtime.discarded


def test_staging_interruption_closes_exactly_once_without_upgrade(composed):
    args = setup(composed)
    service, context = args[:2]
    stage_delegation(*args)
    assert all(not m.get("tool_calls") for m in _snapshot(composed[0], context).backend_messages())
    assert recover_control_calls(service, context)[0]["is_error"]
    assert not recover_control_calls(service, context)
    assert len(_results(composed)) == 1
    assert _snapshot(composed[0], context).to_dto().envelope.schema_version == 5


def test_failed_commit_releases_reservations_without_starting(composed, monkeypatch):
    args = setup(composed)
    service, context = args[:2]
    original = service.transact

    def save(*args, **kwargs):
        if kwargs.get("append_messages"):
            raise RequestError("ADMISSION_PERSIST_FAILED", "disk full")
        return original(*args, **kwargs)

    monkeypatch.setattr(service, "transact", save)
    runtime = Runtime()
    with pytest.raises(RequestError, match="ADMISSION_PERSIST_FAILED"):
        admit_delegation(*args, runtime)
    assert not runtime.started and runtime.discarded == runtime.reserved[::-1]
    assert "delegation_format" not in service.state(context) and not _results(composed)


def test_native_surface_and_invalid_stored_delegation(composed):
    def names(stage, enabled):
        return {s.name for s in build_native_tool_definitions(request_stage=stage, delegation=enabled)}

    assert DELEGATE in names("execution", True)
    assert DELEGATE not in names("execution", False) | names("routing", True) | names(None, True)
    turn = LlmTurn(tool_calls=(LlmToolCall("a", DELEGATE, {}), LlmToolCall("b", "get_statistics", {})))
    with pytest.raises(LlmToolProtocolError):
        turn_to_parsed_response(turn, request_stage="execution")
    args = setup(composed)
    admit_delegation(*args, Runtime())
    raw = args[0].state(args[1])["requests"][0]["dispatches"][0]
    with pytest.raises(RequestError):
        ExecutionDispatch.from_dict(dict(raw, delegation=None))
