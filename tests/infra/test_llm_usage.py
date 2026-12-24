from contextlib import closing, contextmanager
from dataclasses import replace
import json
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from transbridge.application.translation.ai_request_budget import AiRequestBudget, AiRequestCancelledError
from transbridge.infra.assistant_prompt_cache import decorate_assistant_messages
from transbridge.infra.limited_llm_client import LimitedLLMClient
from transbridge.infra.llm_client import AnthropicClient, OpenAICompatibleClient
from transbridge.infra.llm_tool_calling import LlmTurn
from transbridge.infra.llm_transport import LLMClient
from transbridge.infra.llm_usage import LlmUsage, UsageAttempt, single_attempt_client, supports_send_permit
from transbridge.smart_assistant.observability.models import TokenStats


def test_openai_cache_is_subset_and_raw_fields_are_allowlisted():
    attempt = UsageAttempt("openai", "test", "routing")
    attempt.observe(
        {
            "prompt_tokens": 100,
            "completion_tokens": 10,
            "prompt_tokens_details": {"cached_tokens": 80},
            "secret": "must not persist",
        },
        final=True,
    )
    usage = attempt.finish()
    assert (usage.input_tokens, usage.uncached_input_tokens, usage.cache_read_tokens) == (100, 20, 80)
    assert usage.cache_write_tokens is None
    assert usage.completeness == "complete"
    assert "secret" not in usage.to_dict()["raw_usage"]


def test_anthropic_counters_replace_cumulative_snapshots():
    attempt = UsageAttempt("anthropic", "test", "summary")
    attempt.observe({
        "input_tokens": 5,
        "output_tokens": 1,
        "cache_read_input_tokens": 30,
        "cache_creation_input_tokens": 20,
    })
    attempt.observe({"output_tokens": 8})
    attempt.observe({"output_tokens": 12}, final=True)
    usage = attempt.finish()
    assert (usage.input_tokens, usage.output_tokens) == (55, 12)
    assert usage.uncached_input_tokens == 5
    assert usage.source == "reported"


@pytest.mark.parametrize("value", [None, -1, True, "3", 1.5])
def test_invalid_counter_is_unknown(value):
    attempt = UsageAttempt("openai", "test", "execution")
    attempt.observe({"prompt_tokens": value}, final=True)
    assert attempt.finish().input_tokens is None


def test_zero_is_reported_and_distinct_from_unknown():
    attempt = UsageAttempt("openai", "test", "execution")
    attempt.observe({"prompt_tokens": 0, "completion_tokens": 0}, final=True)
    assert attempt.finish().source == "reported"
    assert attempt.finish().completeness == "complete"
    assert UsageAttempt("openai", "test", "execution").finish().source == "unknown"


def test_partial_usage_survives_cancellation_and_missing_cache_is_not_zero():
    attempt = UsageAttempt("anthropic", "test", "execution")
    attempt.observe({"input_tokens": 8, "output_tokens": 1})
    usage = attempt.finish(outcome="cancelled")
    assert usage.completeness == "partial"
    assert usage.input_tokens is None
    assert usage.uncached_input_tokens == 8
    assert usage.cache_read_tokens is None
    assert usage.output_tokens == 1


def test_finish_and_ledger_redelivery_are_idempotent_but_retries_are_distinct():
    delivered = []
    attempt = UsageAttempt("openai", "test", "summary", delivered.append)
    attempt.observe({"prompt_tokens": 10, "completion_tokens": 5}, final=True)
    first = attempt.finish()
    assert attempt.finish() is first
    assert delivered == [first]
    retry = replace(first, attempt_id="retry", retry_of=first.attempt_id)
    stats = TokenStats()
    assert stats.add_usage(first)
    assert not stats.add_usage(first)
    assert stats.add_usage(retry)
    assert stats.usage_totals()["known_input_tokens"] == 20
    assert stats.input_tokens == 0  # The legacy estimate is an independent column.


def test_usage_never_becomes_assistant_content():
    turn = LlmTurn(text="hello", usage=LlmUsage(input_tokens=123))
    assert turn.to_assistant_message() == {"role": "assistant", "content": "hello"}


def test_synthetic_old_provider_payload_baseline_remains_reproducible():
    from transbridge.infra.anthropic_tool_calling import _convert_messages as anthropic_messages
    from transbridge.infra.openai_tool_calling import _convert_messages as openai_messages
    from transbridge.infra.prompt_cache import build_anthropic_system_blocks

    path = Path(__file__).parents[1] / "fixtures/assistant_context_compaction/legacy_usage_baseline.json"
    fixture = json.loads(path.read_text(encoding="utf-8"))
    assert openai_messages(fixture["messages"]) == fixture["normalized_openai_messages"]
    system, messages = build_anthropic_system_blocks(fixture["messages"], enable_cache=False)
    assert system == fixture["normalized_anthropic_system"]
    assert anthropic_messages(messages) == fixture["normalized_anthropic_messages"]


def test_sdk_retry_copy_retains_original_client_and_sets_zero_retries():
    class Client:
        def __init__(self, http, retries=4):
            self.http = http
            self.retries = retries

        def with_options(self, *, max_retries):
            return Client(self.http, max_retries)

    original = Client(object())
    copy = single_attempt_client(original)
    assert copy.retries == 0
    assert original.retries == 4
    assert copy.http is original.http


def test_admission_requires_explicit_keyword_support_and_cannot_fall_back_to_text():
    class TextClient(LLMClient):
        def chat(self, messages, max_tokens=0):
            pytest.fail("the text fallback is not permission-aware")

    def positional(send_permit, /, **kwargs):
        pass

    def aware(*, send_permit=None):
        pass

    client = TextClient()
    assert supports_send_permit(aware)
    assert not supports_send_permit(positional)
    assert not supports_send_permit(lambda **kwargs: None)
    assert not supports_send_permit(client.chat_stream_with_tools)
    with pytest.raises(TypeError, match="send_permit"):
        client.chat_stream_with_tools([], 12, [], lambda _: None, send_permit=aware)


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
@pytest.mark.parametrize("blocked", ["paused", "cancelled", "revoked", "budget exhausted"])
def test_compatibility_retry_is_reauthorized_after_releasing_the_first_slot(monkeypatch, provider, blocked):
    class Rejected(RuntimeError):
        status_code = 400

    budget = AiRequestBudget(1)
    attempts, records, settlements = [], [], []
    reason = None

    @contextmanager
    def permit(attempt):
        assert budget.snapshot().in_flight == 1
        attempts.append(attempt)
        if reason:
            raise PermissionError(reason)
        yield

    def settle(usage):
        nonlocal reason
        settlements.append(budget.snapshot().in_flight)
        records.append(usage)
        reason = blocked

    def send(**kwargs):
        assert budget.snapshot().in_flight == 1
        assert kwargs["max_tokens"] == 12
        assert len(attempts) == 1
        if provider == "openai":
            assert "stream_options" in kwargs
            raise Rejected("stream_options unsupported")
        assert "cache_control" in kwargs
        raise Rejected("cache_control unsupported")

    wire = Mock(side_effect=send)
    sdk = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=wire)),
        messages=SimpleNamespace(stream=wire),
        base_url="https://api.anthropic.com",
    )
    if provider == "openai":
        monkeypatch.setattr("transbridge.infra.openai_client.create_http_client", Mock)
        monkeypatch.setattr(OpenAICompatibleClient, "_make_client", lambda _: sdk)
        delegate = OpenAICompatibleClient("test", "https://api.openai.com/v1", "gpt-4.1")
    else:
        monkeypatch.setattr("transbridge.infra.anthropic_client.create_http_client", Mock)
        monkeypatch.setattr(AnthropicClient, "_make_client", lambda _: sdk)
        delegate = AnthropicClient("test", "claude-sonnet-5-5")
    messages = decorate_assistant_messages(
        [{"role": "system", "content": "rules"}, {"role": "user", "content": "run"}], namespace="session"
    )
    with closing(delegate):
        client = LimitedLLMClient(delegate, budget)
        assert supports_send_permit(client.chat_stream_with_tools)
        with pytest.raises(PermissionError, match=blocked):
            client.chat_stream_with_tools(
                messages, 12, [], lambda _: None, usage_callback=settle, purpose="agent", send_permit=permit
            )
    first, retry = attempts
    assert retry.retry_of == first.attempt_id != retry.attempt_id
    assert first.purpose == retry.purpose == "agent"
    assert settlements == [0]
    assert records == [first.result]
    assert first.result.outcome == "error"
    assert retry.result is None
    assert wire.call_count == 1
    assert budget.snapshot().in_flight == budget.snapshot().waiting == 0
    assert delegate._active_requests == 0


def test_cancellation_inside_permit_is_confirmed_unsent(monkeypatch):
    cancel = Event()
    monkeypatch.setattr("transbridge.infra.openai_client.create_http_client", Mock)
    wire = Mock(side_effect=AssertionError("cancelled send reached SDK"))
    sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=wire)))
    monkeypatch.setattr(OpenAICompatibleClient, "_make_client", lambda _: sdk)
    attempts, records = [], []

    @contextmanager
    def permit(attempt):
        cancel.set()
        try:
            yield
        finally:
            attempts.append(attempt)

    with closing(OpenAICompatibleClient("test", "https://api.openai.com/v1", "gpt-4.1")) as delegate:
        client = LimitedLLMClient(delegate, AiRequestBudget(1), cancel_event=cancel)
        with pytest.raises(AiRequestCancelledError):
            client.chat_stream_with_tools([], 12, [], lambda _: None, usage_callback=records.append, send_permit=permit)
    assert attempts[0].send_started is False
    assert not wire.called and not records
    assert client.budget.snapshot().in_flight == 0
