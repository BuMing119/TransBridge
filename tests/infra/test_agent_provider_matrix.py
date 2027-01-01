# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offline per-attempt admission at the installed SDKs' HTTP boundary."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import json
from threading import Event

import httpx
import pytest

from tests.application.assistant_agents.test_agent_budget import _run, _services, _session
from tests.application.assistant_requests.test_request_repository import _proposal
from tests.config.preset_support import investigation_presets
from tests.conftest import make_entry
from tests.infra.test_limited_llm_client import _wait_until
from tests.routing_fixtures import apply_routing_fixture
from tests.smart_assistant.agents.test_desktop_agents import _runtime
from transbridge.application.assistant_agents.budget import AgentLimits
from transbridge.application.assistant_agents.capabilities import DELEGATE
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.assistant_requests.agent_delegation import admit_delegation
from transbridge.application.assistant_requests.agent_usage import AgentUsage, remaining_parent_tokens
from transbridge.application.assistant_requests.models import ModelBinding
from transbridge.application.translation.ai_request_budget import AiRequestBudget
from transbridge.infra import anthropic_client, openai_client
from transbridge.infra.assistant_prompt_cache import decorate_assistant_messages
from transbridge.infra.limited_llm_client import LimitedLLMClient
from transbridge.infra.llm_client import create_llm_client
from transbridge.infra.llm_usage import UsageAttempt
from transbridge.smart_assistant.agents import agent_loop
from transbridge.smart_assistant.agents.desktop import update_desktop_agents
from transbridge.smart_assistant.context_budget import ContextBudget
from transbridge.smart_assistant.tools.entry_queries import ScopedQueries

pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]


@pytest.mark.parametrize(
    "case", ["parallel", "same_account", "revoke", "wrong", "unknown", "tiny", "hidden", "cropped"]
)
def test_desktop_batch_calls_only_the_selected_service_with_its_own_credentials(composed, tmp_path, monkeypatch, case):
    _, service, context = composed
    store = investigation_presets(tmp_path, shared=case == "same_account", window=1 if case == "tiny" else 16384)
    fast, proof = store.catalog(for_subtasks=True).choices
    main = ModelBinding.capture(proof)
    source = "术语用快速，语气用私人" if case == "hidden" else "术语用快速，语气用精校"
    if case == "cropped":
        source = "用私人检查术语和语气"
    service.accept_input(context, source, selection={}, model_binding=main)
    batch = service.prepare_batch(context)
    proposal = _proposal(batch)
    if case == "cropped":
        proposal["directives"][0].update(span=[3, len(source)], goal=source[3:])
        proposal["directives"][0]["items"][0]["description"] = source[3:]
    apply_routing_fixture(service, context, batch.batch_id, proposal)
    service.scheduler.activate(context.session_id, "view")
    admission = service.scheduler.select_next_turn(
        context.session_id, "view", service.requests(service.state(context)), allowed_tools=(DELEGATE,)
    ).admission
    entry = make_entry(original="A", translation="甲")
    scope = AgentScope(
        source_id="source", version="v1", keys=(entry.identity,), read_batch=lambda _: [entry], current=lambda: True
    )
    sent = []

    def respond(request):
        body = json.loads(request.content)
        goal = json.loads(body["messages"][1]["content"])["goal"]
        model = body["model"]
        account = "a" if case == "same_account" or goal == "术语" else "b"
        matched = request.url.host == f"{account}.test" and (
            request.headers.get("authorization") == f"Bearer local-only-{account}"
        )
        isolated = all(value not in str(body) for value in ("私人", "investigation_services", "适合低成本", "适合语气"))
        first = "stream_options" in body
        sent.append((matched, isolated, goal, model, first))
        if first and goal == "术语":
            if case == "revoke":
                store.save(
                    replace(store.load().get(fast.preset_id), allow_subtasks=False),
                    expected_revision=store.load().revision,
                )
            return httpx.Response(400, json={"error": {"message": "stream_options unsupported"}})
        return _usage_stream("openai")

    monkeypatch.setattr(
        openai_client, "create_http_client", lambda: httpx.Client(transport=httpx.MockTransport(respond))
    )
    runtime = _runtime(service=service, scope=scope, factory=create_llm_client)
    service.agent_runtime = runtime
    assert update_desktop_agents(runtime, None, store=store)
    quick, precise = runtime.desktop_catalog.public_catalog(admission.turn_id, main)["investigation_services"]
    tasks = [
        {"goal": goal, "item_ids": ["answer"], "tools": ["read_entries"], "service_id": model["key"]}
        for goal, model in (("术语", quick), ("语气", precise))
    ]
    if case == "unknown":
        tasks[1]["service_id"] = fast.preset_id
    elif case == "wrong":
        tasks[1]["service_id"] = quick["key"]
    parent = {
        "role": "assistant",
        "content": "",
        "message_id": "parent",
        "control_turn_id": admission.turn_id,
        "tool_calls": [{"id": "call", "name": DELEGATE, "arguments": {"tasks": tasks}}],
    }
    receipt = admit_delegation(service, context, admission, parent, runtime.for_request(context, admission))
    service.scheduler.release(admission)
    if case in {"wrong", "unknown", "tiny", "hidden", "cropped"}:
        assert receipt["is_error"]
        assert not sent and not service.requests(service.state(context))[0].dispatches
        return
    assert not receipt["is_error"], receipt
    _wait_until(lambda: not service.requests(service.state(context))[0].unsettled, timeout=12)
    state = service.state(context)
    request = service.requests(state)[0]
    assert request.model_binding == main
    assert [d.delegation.model_display_name for d in request.dispatches] == ["快速", "精校"]
    assert len(sent) == (2 if case == "revoke" else 3)
    assert all(matched and isolated for matched, isolated, *_ in sent)
    assert {(goal, model) for _, _, goal, model, _ in sent} == {("术语", "quick-test"), ("语气", "proof-test")}
    charges = list(state["agent_usage"].values())
    assert len(charges) == len(sent)
    assert all(row["status"] == "settled" for row in charges)
    assert sum(bool(row["retry_of"]) for row in charges) == (0 if case == "revoke" else 1)
    assert {row["model_display_name"] for row in charges if row["charged_tokens"] == 10} == (
        {"精校"} if case == "revoke" else {"快速", "精校"}
    )
    assert all(secret not in str(state) for secret in ("local-only", "global-only", ".test/"))


def _usage_stream(provider):
    """Report exactly 7 input and 3 output tokens, without any verifiable finding."""
    if provider == "openai":
        body = (
            'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}],'
            '"usage":{"prompt_tokens":7,"completion_tokens":3}}\n\ndata: [DONE]\n\n'
        )
    else:
        events = [
            {
                "type": "message_start",
                "message": {
                    "id": "m",
                    "type": "message",
                    "role": "assistant",
                    "model": "offline",
                    "content": [],
                    "usage": {
                        "input_tokens": 7,
                        "cache_read_input_tokens": 0,
                        "cache_creation_input_tokens": 0,
                        "output_tokens": 0,
                    },
                },
            },
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 3}},
            {"type": "message_stop"},
        ]
        body = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)
    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})


@pytest.fixture(params=["openai", "anthropic"])
def provider(request, monkeypatch):
    name = request.param
    module = openai_client if name == "openai" else anthropic_client

    def create(respond):
        def transport():
            return httpx.Client(transport=httpx.MockTransport(respond))

        monkeypatch.setattr(module, "create_http_client", transport)
        if name == "openai":
            return openai_client.OpenAICompatibleClient("test", "https://api.openai.com/v1", "gpt-test", max_retries=2)
        original = agent_loop.instructions_for
        monkeypatch.setattr(
            agent_loop,
            "instructions_for",
            lambda *args, **kwargs: decorate_assistant_messages(original(*args, **kwargs), namespace="session"),
        )
        return anthropic_client.AnthropicClient(
            "test", "claude-sonnet-5-5", base_url="https://api.anthropic.com", max_retries=2
        )

    return name, create


def _investigate(client, usage, *, grants, cancelled, output_reserve=16):
    run = _run("left")
    entry = make_entry(original="A", translation="甲")
    scope = AgentScope(
        source_id="source", version="v1", keys=(entry.identity,), read_batch=lambda _: [entry], current=lambda: True
    )
    reader = ScopedQueries(
        scope, request_id=run.request_id, revision=run.revision, dispatch_id=run.dispatch_id, run_id=run.run_id
    )
    # Pin the estimator so the two providers share a deterministic 20-token input.
    window = ContextBudget(output_reserve=output_reserve, protocol_margin=0, estimator=lambda _: 10)
    return agent_loop.investigate(
        run,
        client_factory=lambda: client,
        reader=reader,
        definitions=reader.definitions,
        permission=lambda _: grants,
        window=window,
        limits=AgentLimits(rounds=1),
        accounting=usage,
        cancelled=cancelled,
    )


@pytest.mark.parametrize("action", ["cancel", "revoke", "parent_pause", "exhaust", "resume", "transport_failure"])
def test_paused_retry_checks_authority_and_balance_again(provider, action, tmp_path):
    name, create = provider
    budget = AiRequestBudget(1)
    running, stopped = Event(), Event()
    running.set()
    grants = {"read_entries"}
    sent = []
    option = "stream_options" if name == "openai" else "cache_control"

    def respond(request):
        payload = json.loads(request.content)
        sent.append((payload, budget.snapshot().in_flight, service.state(context)["agent_usage"]))
        if len(sent) == 1:
            running.clear()
            return httpx.Response(
                400,
                json={"type": "error", "error": {"type": "invalid_request_error", "message": f"{option} unsupported"}},
            )
        if action == "transport_failure":
            return httpx.Response(503, json={"error": {"message": "unavailable"}})
        return _usage_stream(name)

    with _session(tmp_path / "v2") as (service, context), closing(create(respond)) as delegate:
        usage = AgentUsage(service, context, _run("left"), parent_tokens=72)
        client = LimitedLLMClient(delegate, budget, pause_event=running)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(_investigate, client, usage, grants=grants, cancelled=stopped.is_set)
            try:
                _wait_until(lambda: budget.snapshot().waiting == 1 or future.done(), timeout=5)
                assert not future.done(), future.result()
                assert len(sent) == 1 and budget.snapshot().in_flight == 0
                (first_id,) = sent[0][2]
                first = service.state(context)["agent_usage"][first_id]
                assert first["charged_tokens"] == 36 and first["source"] == "estimated"
                assert first["status"] == "settled" and first["outcome"] == "error" and first["degradation"]
                if action == "cancel":
                    stopped.set()
                    client.cancel()
                elif action == "revoke":
                    grants.clear()
                elif action == "parent_pause":
                    service.command(context, "r", "pause", 1)
                elif action == "exhaust":
                    sibling = AgentUsage(service, context, _run("right"), parent_tokens=72)
                    sibling.reserve(UsageAttempt(name, "test", "delegation"), 20, 16)
            finally:
                running.set()
                budget.notify_state_changed()
            result = future.result(timeout=5)
        # A permitted retry may return token usage but cannot claim success without evidence.
        assert result.status == ("cancelled" if action == "cancel" else "failed")
        assert budget.snapshot().in_flight == budget.snapshot().waiting == 0
        ledger = service.state(context)["agent_usage"]
        own = {key: row for key, row in ledger.items() if row["run_id"] == "run-left"}
        assert len(sent) == len(own) == (2 if action in {"resume", "transport_failure"} else 1)
        for payload, active, snapshot in sent:
            assert active == 1
            (reserved,) = [row for row in snapshot.values() if row["status"] == "reserved"]
            assert payload["max_tokens"] == reserved["reserved_output"] == 16
            assert reserved["reserved_input"] == 20
        assert option in sent[0][0]
        if len(sent) == 2:
            assert option not in sent[1][0]
            assert sent[0][0]["tools"] == sent[1][0]["tools"]
            (retry_id,) = set(own) - {first_id}
            retry = own[retry_id]
            assert retry["retry_of"] == first_id and retry["status"] == "settled"
            assert retry["charged_tokens"] == (10 if action == "resume" else 36)
            assert retry["source"] == ("reported" if action == "resume" else "estimated")


@pytest.mark.parametrize("when", ["after_reserve", "at_transport"])
def test_only_cancellation_before_send_can_release_the_reservation(provider, when, tmp_path, monkeypatch):
    _, create = provider
    stopped = Event()
    budget = AiRequestBudget(1)
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        stopped.set()
        raise httpx.ReadError("cancelled after dispatch", request=request)

    with _session(tmp_path / "v2") as (service, context), closing(create(respond)) as delegate:
        usage = AgentUsage(service, context, _run("left"), parent_tokens=36)
        reserve = usage.reserve

        def reserve_and_stop(*args, **kwargs):
            reserve(*args, **kwargs)
            stopped.set()

        if when == "after_reserve":
            monkeypatch.setattr(usage, "reserve", reserve_and_stop)
        client = LimitedLLMClient(delegate, budget, cancel_event=stopped)
        result = _investigate(client, usage, grants={"read_entries"}, cancelled=stopped.is_set)
        assert result.status == "cancelled"
        assert budget.snapshot().in_flight == budget.snapshot().waiting == 0
        (charge,) = service.state(context)["agent_usage"].values()
        if when == "after_reserve":
            assert not sent and charge["status"] == "unsent"
            assert charge["charged_tokens"] == 0 and usage.remaining() == 36
        else:
            assert len(sent) == 1 and charge["status"] == "settled"
            assert charge["charged_tokens"] == 36 and usage.remaining() == 0
            assert charge["source"] == "estimated" and charge["outcome"] == "cancelled"


@pytest.mark.parametrize("balance", [20, 21])
def test_automatic_output_limit_must_fit_the_parent_balance(provider, balance, tmp_path):
    _, create = provider
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return httpx.Response(503, json={"error": {"message": "unavailable"}})

    with _session(tmp_path / "v2") as (service, context), closing(create(respond)) as delegate:
        usage = AgentUsage(service, context, _run("left"), parent_tokens=balance)
        client = LimitedLLMClient(delegate, AiRequestBudget(1))
        _investigate(client, usage, grants={"read_entries"}, cancelled=lambda: False, output_reserve=0)
        ledger = service.state(context).get("agent_usage", {})
        assert len(sent) == len(ledger) == balance - 20
        if sent:
            (row,) = ledger.values()
            assert sent[0]["max_tokens"] == row["reserved_output"] == 1
            assert usage.remaining() == 0


def test_interrupted_usage_commit_keeps_upper_bound_until_late_report(provider, tmp_path, monkeypatch):
    name, create = provider
    sent, reports = [], []

    def respond(request):
        sent.append(json.loads(request.content))
        return _usage_stream(name)

    def interrupted(report):
        reports.append(report)
        raise OSError("simulated failure committing final counters")

    path = tmp_path / "v2"
    with _session(path) as (service, context), closing(create(respond)) as delegate:
        usage = AgentUsage(service, context, _run("left"))
        monkeypatch.setattr(usage, "settle", interrupted)
        client = LimitedLLMClient(delegate, AiRequestBudget(1))
        _investigate(client, usage, grants={"read_entries"}, cancelled=lambda: False)
        (report,) = reports
        assert report.completeness == "complete" and len(sent) == 1
        assert service.state(context)["agent_usage"][report.attempt_id]["status"] == "reserved"

    with closing(_services(path)) as services:
        service = services.gui_session_commands.assistant_requests
        state = service.ensure_recovered(context)
        assert state["agent_usage"][report.attempt_id]["source"] == "estimated"
        assert remaining_parent_tokens(state, "r", limit=36) == 0
        usage = AgentUsage(service, context, _run("left"))
        usage.settle(report)
        usage.settle(report)
        assert remaining_parent_tokens(service.state(context), "r", limit=36) == 26
        assert len(sent) == 1
