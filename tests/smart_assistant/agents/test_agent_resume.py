# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One explicit user instruction authorizes one new attempt against a verified result."""

import json
from threading import Event
from types import SimpleNamespace

import pytest

from tests.application.assistant_requests.test_agent_delegation import setup
from tests.routing_fixtures import apply_routing_fixture
from transbridge.application.assistant_agents.capabilities import RESUME_AGENT, SEND_MESSAGE
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.assistant_requests.agent_delegation import admit_delegation
from transbridge.application.assistant_requests.control_operations import run_control_call
from transbridge.application.assistant_requests.models import UserRequest
from transbridge.application.tasks import TaskRuntime
from transbridge.application.translation.ai_request_budget import AiRequestBudget
from transbridge.bootstrap.adapters import SystemClock, UuidGenerator
from transbridge.smart_assistant.agents.agent_protocol import investigation_context
from transbridge.smart_assistant.agents.agent_runtime import AgentRuntime
from transbridge.smart_assistant.context_budget import ContextBudget
from transbridge.smart_assistant.conversation_manager import ConversationManager
from transbridge.smart_assistant.native_tools import build_native_tool_definitions, turn_to_parsed_response

from .test_agent_loop import Script, call, make_entry, respond

pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]


def test_batch_edits_only_extend_the_active_investigation_turn():
    from transbridge.application.assistant_requests.models import ItemKind
    from transbridge.infra.llm_tool_calling import LlmToolDefinition
    from transbridge.smart_assistant.agents.agent_protocol import investigation_tools

    schema = {"properties": {"new_translation": {"type": "string"}, "new_stage": {"type": "integer"}}}
    tools = (LlmToolDefinition("edit_translation", "", schema),)
    runtime = SimpleNamespace(edits_enabled=True)
    admission = SimpleNamespace(ready_item_ids=("edit",))
    dispatch = SimpleNamespace(delegation=object(), execution=SimpleNamespace(request_revision=1))
    item = SimpleNamespace(item_id="edit", kind=ItemKind.EXECUTION)
    request = SimpleNamespace(items=(item,), revision=1, dispatches=(dispatch,))
    (batch,) = investigation_tools(tools, runtime, request, admission)
    assert set(batch.input_schema["properties"]) == {"new_translation", "additional_edits"}
    assert set(schema["properties"]) == {"new_translation", "new_stage"}
    for enabled, revision, kind in [
        (False, 1, ItemKind.EXECUTION),
        (True, 2, ItemKind.EXECUTION),
        (True, 1, ItemKind.ANSWER),
    ]:
        runtime.edits_enabled, request.revision, item.kind = enabled, revision, kind
        assert investigation_tools(tools, runtime, request, admission) is tools


def test_optional_controls_and_fields_follow_independent_flags():
    def tools(**kwargs):
        return {t.name: t for t in build_native_tool_definitions(request_stage="execution", **kwargs)}

    options = SimpleNamespace(messaging_enabled=True, resume_enabled=True, templates=object(), models=object())
    assert {RESUME_AGENT, SEND_MESSAGE, "delegate_agents"}.isdisjoint(tools(agent_runtime=options))
    normal = tools(delegation=True)
    assert {RESUME_AGENT, SEND_MESSAGE}.isdisjoint(normal)
    active = tools(delegation=True, agent_runtime=options)
    assert set(active) - set(normal) == {RESUME_AGENT, SEND_MESSAGE}

    def fields(mapping):
        return set(mapping["delegate_agents"].input_schema["properties"]["tasks"]["items"]["properties"])

    assert fields(active) - fields(normal) == {"service_id", "template"}
    assert set(normal) == set(tools(delegation=True))
    assert {RESUME_AGENT, SEND_MESSAGE}.isdisjoint(tools(agent_runtime=options, agent_results=True))


@pytest.mark.parametrize(
    "case", ["success", "vague", "expired", "revoked", "exhausted", "disabled", "missing", "new_revision"]
)
def test_continue_from_user_instruction_never_reuses_previous_execution(composed, case):
    service, context, first, parent = setup(composed)
    grants = {"query_scoped_entries", "read_entries"}
    proposal = parent["tool_calls"][0]["arguments"]["tasks"]
    del proposal[1:]
    proposal[0].update(tools=sorted(grants), output="explain")
    row = make_entry(original="A", translation="甲")
    scope = AgentScope(
        source_id="source", version="v1", keys=(row.identity,), read_batch=lambda keys: [row], current=lambda: True
    )
    clients = []

    def factory():
        client = Script(respond)
        clients.append(client)
        return client

    runtime = AgentRuntime(
        service,
        TaskRuntime(id_generator=UuidGenerator(), clock=SystemClock()),
        scope_for=lambda c, r: scope,
        grants_for=lambda c, r: grants,
        client_factory=factory,
        window=ContextBudget(output_reserve=200),
        outbound=AiRequestBudget(1),
        enabled=True,
        resume_enabled=True,
        messaging_enabled=True,
    )
    service.agent_runtime = runtime
    done = Event()

    def notify(session_id):
        if not service.requests(service.state(context))[0].unsettled:
            done.set()

    service.subscribe(notify)
    assert not admit_delegation(service, context, first, parent, runtime.for_request(context, first))["is_error"]
    service.scheduler.release(first)
    assert done.wait(8)
    (request,) = service.requests(service.state(context))
    (old,) = request.dispatches
    assert old.status == "completed"
    text = "继续" if case == "vague" else f"继续调查 {old.run_id}"
    service.accept_input(context, text, selection={}, command_id="continue")
    batch = service.prepare_batch(context)
    from transbridge.smart_assistant.request_router import routing_messages

    def target(enabled):
        messages = routing_messages(batch, (request,), resume_enabled=enabled)
        return json.loads(messages[-1]["content"])["inputs"][0].get("continue_request_id")

    assert target(False) is None
    assert target(True) == (None if case == "vague" else first.request_id)
    directive = {
        "local_id": "new",
        "message_id": "continue",
        "span": [0, len(text)],
        "action": "RESUME",
        "target_id": first.request_id,
        "expected_revision": 1,
    }
    state = apply_routing_fixture(service, context, batch.batch_id, {"protocol_version": 1, "directives": [directive]})
    assert service.requests(state)[0].source_message_ids[-1] == "continue"
    if case == "exhausted":

        def exhaust(state):
            next(iter(state["agent_usage"].values()))["charged_tokens"] = 120_000

        service.transact(context, exhaust)
    if case == "disabled":
        runtime.resume_enabled = False
    if case == "new_revision":
        service.command(context, first.request_id, "amend", 1, source_message_id="continue", goal="new target")
    if case == "revoked":
        grants.clear()
    if case == "missing":
        from dataclasses import replace

        service.update_request(
            context,
            first.request_id,
            lambda r: replace(r, dispatches=(replace(old, delegation=replace(old.delegation, result_ref="")),)),
        )

    def admit():
        state = service.state(context)
        return service.scheduler.select_next_turn(
            context.session_id, "view", service.requests(state), allowed_tools=(RESUME_AGENT, SEND_MESSAGE)
        ).admission

    second = admit()
    if case == "success":
        state = service.state(context)
        catalog = investigation_context(runtime, service.requests(state)[0], state, second)
        assert "continue" in catalog["investigation_sources"]

    def make_call(admission, identity):
        turn = call(
            RESUME_AGENT, {"run_id": old.run_id, "version": old.last_sequence + int(case == "expired")}, identity
        )
        chat = ConversationManager()
        chat.add_assistant_turn(turn)
        return (
            service,
            context,
            admission,
            turn_to_parsed_response(turn, request_stage="execution"),
            chat.reserve_control_call(identity, admission.turn_id),
        )

    done.clear()
    args = make_call(second, "resume")
    receipt = run_control_call(*args)
    assert receipt["name"] == RESUME_AGENT
    service.scheduler.release(second)
    assert run_control_call(*args) == receipt
    if case != "success":
        assert receipt["is_error"], case
        assert len(clients) == 1 and len(service.state(context)["agent_usage"]) == 3
        return
    assert not receipt["is_error"] and done.wait(8)
    state = service.state(context)
    (request,) = service.requests(state)
    assert UserRequest.from_dict(request.to_dict()) == request
    assert len(request.dispatches) == 2
    new = request.dispatches[-1]
    assert new.status == "completed" and new.run_id != old.run_id and new.job_id != old.job_id
    assert new.delegation.resumed_from == old.run_id and new.delegation.resume_source == "continue"
    assert new.delegation.output == "explain"
    task = json.loads(clients[1].sent[0][0][1]["content"])
    assert task["previous_result"]["findings"] == [{"reason": "核实"}]
    assert "evidence_id" not in repr(task)
    assert len(state["agent_usage"]) == 6 and not request.effects
    assert run_control_call(*make_call(admit(), "second-resume"))["is_error"]
    assert len(clients) == 2
