"""Use real Session transactions and transcript storage for delegated pages."""

from dataclasses import replace
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from tests.application.assistant_requests.test_request_repository import _snapshot
from transbridge.application.assistant_context.models import PreparationWait
from transbridge.application.assistant_context.state_queries import read_request_state
from transbridge.application.assistant_requests.agent_access import require_agent_access
from transbridge.application.assistant_requests.agent_report import answer_report
from transbridge.application.assistant_requests.agent_results import read_agent_result
from transbridge.application.assistant_requests.control_results import (
    CONTROL_RESULT_TOOLS,
    commit_control_result,
    finish_control_calls,
)
from transbridge.application.assistant_requests.models import (
    AssistantExecutionRef,
    Delegation,
    ExecutionDispatch,
    RequestError,
    RequestItem,
    UserRequest,
)
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.config.llm import LLMConfig
from transbridge.smart_assistant.context_budget import ContextBudget
from transbridge.smart_assistant.context_runtime import ContextRuntime
from transbridge.smart_assistant.request_model_input import RequestModelInput

pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]


@pytest.fixture
def admitted(composed):
    _, service, context = composed
    data = {
        "kind": "assistant_agent_result",
        "version": 1,
        "request_id": "r",
        "revision": 1,
        "dispatch_id": "child",
        "run_id": "run",
        "findings": [{"reason": "original-evidence"}],
        "coverage": {"complete": 1, "total": 2},
    }
    ref = service.transcript_store.write_artifact(context.session_id, json.dumps(data).encode())
    grant = Delegation("batch", 0, "fixed-scope", "Review", ("read_entries",), ("private-skill",), ref.path)
    execution = AssistantExecutionRef("r", 1, ("i",), "attempt", "child", "turn", context.session_id)
    child = ExecutionDispatch("child", execution, "job", "run", "completed", 4, delegation=grant)
    ordinary = ExecutionDispatch("normal", replace(execution, dispatch_id="normal"), "j", "run2", "completed")
    request = UserRequest("r", context.session_id, "Goal", (RequestItem("i", "Check"),), dispatches=(child, ordinary))
    service.transact(
        context,
        lambda state: state.update(
            delegation_format=1, requests=[request.to_dict()], agent_results={"run": {"coverage": data["coverage"]}}
        ),
        artifact_refs=(ref,),
    )
    service.agent_runtime = SimpleNamespace(authorized=lambda _ctx, _req, d: d.delegation.scope_ref == "fixed-scope")
    service.scheduler.activate(context.session_id, "view")
    return service.scheduler.select_next_turn(
        context.session_id, "view", (request,), allowed_tools=tuple(CONTROL_RESULT_TOOLS)
    ).admission


def _commit(service, context, admission, name, identity, read):
    parent = {
        "role": "assistant",
        "control_turn_id": admission.turn_id,
        "message_id": "parent-" + identity,
        "content": "",
        "tool_calls": [{"id": identity, "name": name, "arguments": {}}],
    }
    service.save_history(context, [parent], request_id=admission.request_id)
    return commit_control_result(service, context, admission, identity, name, read)


def _result(service, context):
    return read_agent_result(service, context, "r", run_id="run", version=4, offset=0, limit=2000)


@pytest.mark.parametrize("damage", ["revision", "revoked", "narrowed", "missing", "runtime"])
def test_original_derived_and_replayed_receipts_require_the_same_current_grant(composed, admitted, damage):
    services, service, context = composed
    page = _commit(service, context, admitted, "read_agent_result", "a", lambda: _result(service, context))
    derived = _commit(
        service,
        context,
        admitted,
        "read_request_result",
        "b",
        lambda: service.read_result(context, "r", page["message_id"]),
    )
    assert "original-evidence" in service.read_result(context, "r", derived["message_id"])["text"]
    with pytest.raises(RequestError):
        require_agent_access(service, context, "other", "run")
    if damage == "revision":
        service.transact(context, lambda state: state["requests"][0].update(revision=2))
    elif damage == "revoked":
        service.agent_runtime.authorized = lambda *_: False
    elif damage == "narrowed":

        def narrow(state):
            state["requests"][0]["dispatches"][0]["delegation"]["scope_ref"] = "less"

        service.transact(context, narrow)
    elif damage == "missing":
        service.transact(context, lambda state: state.pop("agent_page_sources"))
    else:
        service.agent_runtime = None
    snapshot = _snapshot(services, context)
    for receipt in (page, derived):
        with pytest.raises(RequestError, match="REQUEST_SCOPE_MISMATCH"):
            service.read_result(context, "r", receipt["message_id"], offset=1)
        with pytest.raises(RequestError, match="REQUEST_SCOPE_MISMATCH"):
            finish_control_calls(service, context, admitted, [(receipt["tool_call_id"], receipt["name"])])
    with pytest.raises(RequestError, match="REQUEST_SCOPE_MISMATCH"):
        commit_control_result(service, context, admitted, "a", "read_agent_result", lambda: pytest.fail("no retry"))
    if damage != "missing":
        with pytest.raises(RequestError, match="REQUEST_SCOPE_MISMATCH"):
            _result(service, context)
    assert _snapshot(services, context) == snapshot


def test_state_pages_and_coverage_receipts_hide_private_dispatch_fields_and_recheck_grants(composed, admitted):
    _, service, context = composed
    ordinary = json.loads(read_request_state(service, context, admitted, "dispatches")["text"])
    assert [row["dispatch_id"] for row in ordinary] == ["normal"]
    assert "delegation" not in ordinary[0]
    agents = _commit(
        service,
        context,
        admitted,
        "read_request_state",
        "a",
        lambda: read_request_state(service, context, admitted, "agents"),
    )
    assert "run" in agents["content"]
    assert not any(token in agents["content"] for token in ("private-skill", "fixed-scope", "assistant/"))
    args = {"dispositions": {"i": "answered"}, "finding_refs": [{"run_id": "run", "version": 4, "index": 0}]}
    report = _commit(
        service,
        context,
        admitted,
        "report_answer_coverage",
        "b",
        lambda: answer_report(service, context, admitted, args),
    )
    assert json.loads(report["content"])["investigations"][0]["coverage"] == {"complete": 1, "total": 2}
    service.agent_runtime.authorized = lambda *_: False
    for receipt in (agents, report):
        with pytest.raises(RequestError):
            service.read_result(context, "r", receipt["message_id"])
    with pytest.raises(RequestError):
        read_request_state(service, context, admitted, "agents")


def test_reopen_preserves_audit_but_stops_context_before_another_model_call(composed, admitted):
    services, service, context = composed
    page = _commit(service, context, admitted, "read_agent_result", "a", lambda: _result(service, context))
    request = service.requests(service.state(context))[0]
    prepared = RequestModelInput((), (), ContextBudget(), request=request)
    runtime = ContextRuntime(service, context, admitted, client=object(), config=LLMConfig())
    messages, _ = runtime.prepare(prepared)
    assert "original-evidence" in str(messages)
    reopened = build_persistence_v2_services(
        services.root, id_factory=lambda: uuid4().hex, timestamp_factory=lambda: "now"
    )
    try:
        restored = reopened.gui_session_commands.assistant_requests
        restored.agent_runtime = service.agent_runtime
        restored.transact(context, lambda state: state["requests"][0].update(lease_epoch=1))
        assert "original-evidence" in restored.read_result(context, "r", page["message_id"])["text"]
        restored.scheduler.activate(context.session_id, "new")
        turn = restored.scheduler.select_next_turn(
            context.session_id, "new", restored.requests(restored.state(context))
        )
        runtime = ContextRuntime(restored, context, turn.admission, client=object(), config=LLMConfig())
        restored.agent_runtime.authorized = lambda *_: False
        with pytest.raises(PreparationWait, match="CONTEXT_SCOPE_CHANGED"):
            runtime.prepare(prepared)
        assert restored.state(context)["context_waits"]["r"]["code"] == "CONTEXT_SCOPE_CHANGED"
        assert page["content"] in [m.get("content") for m in _snapshot(reopened, context).backend_messages()]
    finally:
        reopened.close()
