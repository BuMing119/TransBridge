# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exercise the actual task runtime, real Session store and a scripted native provider."""

from copy import deepcopy
from threading import Event

import pytest

from tests.application.assistant_requests.test_agent_delegation import setup
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.assistant_requests.agent_delegation import admit_delegation
from transbridge.application.assistant_requests.agent_report import answer_report
from transbridge.application.assistant_requests.agent_results import agent_index, read_agent_result
from transbridge.application.assistant_requests.models import RequestError
from transbridge.application.assistant_requests.scheduler import ready_item_ids
from transbridge.application.tasks import TaskRuntime
from transbridge.application.translation.ai_request_budget import AiRequestBudget
from transbridge.bootstrap.adapters import SystemClock, UuidGenerator
from transbridge.smart_assistant.agents.agent_runtime import AgentRuntime
from transbridge.smart_assistant.context_budget import ContextBudget

from .test_agent_loop import Script, make_entry, respond

pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]


@pytest.mark.parametrize("fail_first_write", [False, True])
def test_two_investigations_publish_separate_verified_reports(composed, monkeypatch, fail_first_write):
    service, context, admission, parent = setup(composed)
    writes = []
    original = service.transcript_store.write_artifact

    def save(session, raw):
        if b"assistant_agent_result" in raw:
            writes.append(raw)
            if fail_first_write and len(writes) == 1:
                raise OSError("transient storage failure")
        return original(session, raw)

    monkeypatch.setattr(service.transcript_store, "write_artifact", save)
    grants = {"query_scoped_entries", "read_entries"}
    for task in parent["tool_calls"][0]["arguments"]["tasks"]:
        task["tools"] = sorted(grants)
    row = make_entry(original="A", translation="甲")
    scope = AgentScope(
        source_id="source", version="v1", keys=(row.identity,), read_batch=lambda keys: [row], current=lambda: True
    )
    tasks = TaskRuntime(id_generator=UuidGenerator(), clock=SystemClock())
    clients = []

    def factory():
        client = Script(respond)
        clients.append(client)
        return client

    agents = AgentRuntime(
        service,
        tasks,
        scope_for=lambda c, r: scope,
        grants_for=lambda c, r: grants,
        client_factory=factory,
        window=ContextBudget(output_reserve=200),
        outbound=AiRequestBudget(1),
        enabled=True,
        edits_enabled=True,
    )
    service.agent_runtime = agents
    finished = Event()

    def changed(session_id):
        if not service.requests(service.state(context))[0].unsettled:
            finished.set()

    service.subscribe(changed)
    runtime = agents.for_request(context, admission)
    receipt = admit_delegation(service, context, admission, parent, runtime)
    service.scheduler.release(admission)
    assert not receipt["is_error"]
    assert finished.wait(8), service.state(context).get("agent_results")
    state = service.state(context)
    (request,) = service.requests(state)
    index = agent_index(request, state)
    assert len(index) == 2 and all(r["status"] == "completed" for r in index), index
    assert len(clients) == 2 and len(state["agent_usage"]) == 6
    assert len(writes) == 2 + int(fail_first_write) and len(set(writes)) == 2
    assert all(r["status"] == "settled" for r in state["agent_usage"].values())
    assert ready_item_ids(request) == ("answer",) and not request.evidence
    assert all(r["coverage"]["complete"] == 1 for r in index)
    assert all("path" not in str(r) for r in index)
    refs = [{"run_id": r["run_id"], "version": r["version"], "index": 0} for r in index]
    args = {"finding_refs": refs, "dispositions": {"answer": "answered"}}
    report = answer_report(service, context, admission, args)
    assert [r["coverage"]["complete"] for r in report["investigations"]] == [1, 1]
    forged = deepcopy(args)
    forged["finding_refs"][0]["index"] = 20
    with pytest.raises(RequestError):
        answer_report(service, context, admission, forged)

    def page():
        return read_agent_result(
            service,
            context,
            request.request_id,
            run_id=index[0]["run_id"],
            version=index[0]["version"],
            offset=0,
            limit=2000,
        )

    assert agents.edits_enabled
    agents.enabled = False
    assert not agents.edits_enabled
    assert "甲" in page()["text"]
    assert agents.for_request(context, admission) is None
    before = scope
    scope = AgentScope(source_id="source", version="v1", keys=(), read_batch=lambda keys: [], current=lambda: True)
    with pytest.raises(RequestError):
        page()
    scope = before
    grants.clear()
    with pytest.raises(RequestError):
        page()
