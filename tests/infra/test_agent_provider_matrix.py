# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offline per-attempt admission at the installed SDKs' HTTP boundary."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from threading import Event

import httpx
import pytest

from tests.application.assistant_agents.test_agent_budget import _run, _services, _session
from tests.conftest import make_entry
from tests.infra.test_limited_llm_client import _wait_until
from transbridge.application.assistant_agents.budget import AgentLimits
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.assistant_requests.agent_usage import AgentUsage, remaining_parent_tokens
from transbridge.application.translation.ai_request_budget import AiRequestBudget
from transbridge.infra import anthropic_client, openai_client
from transbridge.infra.assistant_prompt_cache import decorate_assistant_messages
from transbridge.infra.limited_llm_client import LimitedLLMClient
from transbridge.infra.llm_usage import UsageAttempt
from transbridge.smart_assistant.agents import agent_loop
from transbridge.smart_assistant.context_budget import ContextBudget
from transbridge.smart_assistant.tools.entry_queries import ScopedQueries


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
