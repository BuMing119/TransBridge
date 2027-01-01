# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from copy import deepcopy
from types import SimpleNamespace

import pytest

from tests.application.assistant_context.test_history_queries import _request
from tests.application.assistant_requests.test_control_results import _results, _setup
from tests.application.assistant_requests.test_request_repository import _proposal, _snapshot
from tests.routing_fixtures import apply_routing_fixture
from transbridge.application.assistant_agents.capabilities import DELEGATE
from transbridge.application.assistant_agents.models import AgentRun
from transbridge.application.assistant_requests.agent_delegation import admit_delegation, stage_delegation
from transbridge.application.assistant_requests.agent_messages import action_sources, request_instructions
from transbridge.application.assistant_requests.control_operations import recover_control_calls
from transbridge.application.assistant_requests.models import ExecutionDispatch, RequestError
from transbridge.application.assistant_requests.recovery import recover_request
from transbridge.application.assistant_requests.routing_recovery import resolve_routing_input
from transbridge.application.assistant_requests.scheduler import ready_item_ids
from transbridge.infra.llm_tool_calling import LlmToolCall, LlmToolProtocolError, LlmTurn
from transbridge.persistence.v2 import SESSION_SCHEMA_VERSION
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
    assert _snapshot(composed[0], context).to_dto().envelope.schema_version == SESSION_SCHEMA_VERSION
    runtime = Runtime()
    receipt = admit_delegation(service, context, admission, parent, runtime)
    assert not receipt["is_error"]
    assert runtime.started == runtime.reserved and len(runtime.started) == 2
    state = service.state(context)
    assert "pending_delegation" not in state
    (request,) = service.requests(state)
    assert not request.effects and not ready_item_ids(request)
    assert [d.delegation.goal for d in request.dispatches] == ["terms", "voice"]
    assert _snapshot(composed[0], context).to_dto().envelope.schema_version == SESSION_SCHEMA_VERSION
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
def test_invalid_batch_never_reserves_or_dispatches(composed, extra):
    service, context, admission, parent = setup(composed)
    parent["tool_calls"][0]["arguments"]["tasks"][1].update(extra)
    runtime = Runtime()
    receipt = admit_delegation(service, context, admission, parent, runtime)
    assert receipt["is_error"] and not runtime.reserved
    assert not service.requests(service.state(context))[0].dispatches
    assert _results(composed) == [receipt]


def test_half_reserved_batch_rolled_back(composed):
    args = setup(composed)
    runtime = Runtime(fail_at=1)
    assert admit_delegation(*args, runtime)["is_error"]
    assert not runtime.started and len(runtime.reserved) == 1 and runtime.reserved == runtime.discarded


@pytest.mark.parametrize("kind", ["restart", "replan"])
def test_retry_model_choice_uses_verified_original_input_without_new_control_authority(composed, kind):
    _, service, context = composed
    text = "请用快速检查术语"
    if kind == "restart":
        identity = _request(service, context, text)
        service.command(context, identity, "cancel", 1)
        successor = service.restart(context, identity, text="这不是用户的原话", command_id="retry")
    else:
        service.accept_input(context, text, command_id="original", selection={})
        batch = service.prepare_batch(context)
        proposal = _proposal(batch)
        proposal["directives"][0]["items"] = []
        apply_routing_fixture(service, context, batch.batch_id, proposal)
        resolve_routing_input(service, context, batch.batch_id, "d0", action="replan", command_id="retry")
        retried = service.prepare_batch(context)
        state = apply_routing_fixture(service, context, retried.batch_id, _proposal(retried))
        successor = service.requests(state)[-1]
    state = service.state(context)
    assert request_instructions(successor, state) == (text,)
    assert not action_sources(successor, state, "supplement")
    assert not request_instructions(successor, state, recheck_source="retry")
    state["management_commands"].pop("retry")
    assert not request_instructions(successor, state)


@pytest.mark.parametrize("text", ["继续", "查看依据", "再检查一次术语", "他说“重查术语”"])
def test_ordinary_delegation_cannot_bypass_verified_recheck(composed, text):
    service, context, original, parent = setup(composed)
    service.scheduler.release(original)
    identity = _request(service, context, text, "new")
    request = next(r for r in service.requests(service.state(context)) if r.request_id == identity)
    admission = service.scheduler.select_next_turn(
        context.session_id, "view", (request,), allowed_tools=(DELEGATE,)
    ).admission
    parent["control_turn_id"] = admission.turn_id
    runtime = Runtime()
    receipt = admit_delegation(service, context, admission, parent, runtime)
    assert receipt["is_error"] and not runtime.reserved and not runtime.started


def test_staging_interruption_closes_exactly_once(composed):
    args = setup(composed)
    service, context = args[:2]
    stage_delegation(*args)
    assert all(not m.get("tool_calls") for m in _snapshot(composed[0], context).backend_messages())
    assert recover_control_calls(service, context)[0]["is_error"]
    assert not recover_control_calls(service, context)
    assert len(_results(composed)) == 1
    assert _snapshot(composed[0], context).to_dto().envelope.schema_version == SESSION_SCHEMA_VERSION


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
    assert not service.requests(service.state(context))[0].dispatches and not _results(composed)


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
        ExecutionDispatch.from_dict(dict(raw, delegation={}))
