# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Check both the shared outbound limit and the app's three-worker queue."""

from copy import deepcopy
from threading import Event, Lock

import pytest

from tests.application.assistant_requests.test_agent_delegation import setup
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.assistant_requests.agent_delegation import admit_delegation
from transbridge.application.tasks import BoundedThreadPoolBackend, TaskRuntime
from transbridge.application.translation.ai_request_budget import AiRequestBudget
from transbridge.bootstrap.adapters import SystemClock, UuidGenerator
from transbridge.smart_assistant.agents.agent_runtime import AgentRuntime
from transbridge.smart_assistant.context_budget import ContextBudget

from .test_agent_loop import Script, make_entry, respond

pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]


@pytest.mark.parametrize("capacity", [1, 3])
def test_four_jobs_fill_the_available_lanes_then_finish_without_replaying(composed, capacity):
    service, context, admission, parent = setup(composed)
    grants = {"query_scoped_entries", "read_entries"}
    proposals = parent["tool_calls"][0]["arguments"]["tasks"]
    proposals.extend(deepcopy(proposals))
    for index, task in enumerate(proposals):
        task.update(goal=f"review {index}", tools=sorted(grants))
    row = make_entry(original="A", translation="甲")
    scope = AgentScope(
        source_id="source", version="v1", keys=(row.identity,), read_batch=lambda keys: [row], current=lambda: True
    )
    saturated, release, done = Event(), Event(), Event()
    lock = Lock()
    peak = active = 0

    def send(messages):
        nonlocal peak, active
        with lock:
            active += 1
            peak = max(active, peak)
            if active == capacity:
                saturated.set()
        try:
            assert release.wait(10)
            return respond(messages)
        finally:
            with lock:
                active -= 1

    def changed(session_id):
        if not service.requests(service.state(context))[0].unsettled:
            done.set()

    service.subscribe(changed)
    backend = BoundedThreadPoolBackend(max_workers=3)
    runtime = TaskRuntime(id_generator=UuidGenerator(), clock=SystemClock(), backend=backend)
    agents = AgentRuntime(
        service,
        runtime,
        scope_for=lambda c, r: scope,
        grants_for=lambda c, r: grants,
        client_factory=lambda: Script(send),
        window=ContextBudget(output_reserve=200),
        outbound=AiRequestBudget(capacity),
        enabled=True,
    )
    service.agent_runtime = agents
    try:
        receipt = admit_delegation(service, context, admission, parent, agents.for_request(context, admission))
        assert not receipt["is_error"]
        assert saturated.wait(7)
        assert len(service.state(context)["agent_usage"]) == capacity
        release.set()
        assert done.wait(12)
        state = service.state(context)
        (request,) = service.requests(state)
        assert len(request.dispatches) == 4 and all(d.status == "completed" for d in request.dispatches)
        assert len(state["agent_usage"]) == 12 and peak == capacity
    finally:
        release.set()
        assert backend.close(timeout=12)
