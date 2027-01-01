from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from transbridge.application.local_logs import read_events, read_requests, shutdown_logs
from transbridge.application.translation.ai_request_budget import AiRequestBudget
from transbridge.application.translation.proofread_log_recovery import recover_proofread_logs
from transbridge.infra.limited_llm_client import LimitedLLMClient
from transbridge.infra.llm_client import AnthropicClient, OpenAICompatibleClient
from transbridge.infra.llm_request_config import TRANSLATION_OUTPUT_TOKENS
from transbridge.infra.llm_structured_outputs import (
    LlmOutputSchema,
    LlmStructuredOutputInvalidResponseError,
    attach_structured_output_directive,
    extract_structured_output_directive,
    validate_structured_output,
)
from transbridge.infra.prepared_llm_request import PreparedLlmRequest
from transbridge.ui.tools.ai_translator.llm_log_reader import read_log_tail
from transbridge.ui.tools.ai_translator.workflow_log_store import WorkflowLogStore
from transbridge.ui.tools.ai_translator.workflow_logging_client import WorkflowLoggingLLMClient


def _content(store: WorkflowLogStore, channel: str = "llm_call_001") -> str:
    store.close()
    return (Path(store.log_dir) / f"{channel}.log").read_text(encoding="utf-8")


def test_log_store_can_share_an_existing_translation_run_directory(tmp_path: Path) -> None:
    run_dir = tmp_path / "existing-run"
    store = WorkflowLogStore("plugin.esp", workflow="translation", log_dir=run_dir)

    store.write_line("diagnostic", "visible")
    store.close()

    assert store.log_dir == str(run_dir)
    assert (run_dir / "diagnostic.log").read_text(encoding="utf-8") == "visible\n"


def test_prepared_logging_reserves_id_and_logs_after_budget_admission(tmp_path: Path) -> None:
    class _Client:
        def chat(self, messages, max_tokens=0):
            return f"response:{messages[0]['content']}:{max_tokens}"

        def cancel(self) -> None:
            pass

    budget = AiRequestBudget(1)
    store = WorkflowLogStore("plugin.esp", workflow="mixed", log_base=tmp_path)
    client = WorkflowLoggingLLMClient(
        LimitedLLMClient(_Client(), budget),
        store,
    )
    result = client.chat_prepared(lambda: [{"role": "user", "content": "prepared prompt"}], 30)

    assert result == "response:prepared prompt:30"
    content = _content(store)
    assert content.index("[CALL 001]") < content.index("[REQUEST TO LLM]")
    assert "prepared prompt" in content
    assert "response:prepared prompt:30" in content
    assert "[REQUEST BUDGET]" in content
    assert "preparation_wait_ms=" in content and "preparation_ms=" in content
    assert "scope=logical_model_call" in content
    assert content.count("[END CALL]") == 1
    assert budget.snapshot().in_flight == 0


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("limited", [False, True])
def test_split_request_logging_preserves_preparation_boundary_and_final_prompt(tmp_path, streaming, limited):
    budget = AiRequestBudget(1)
    events = []

    class Client:
        def chat(self, messages, max_tokens=0):
            assert messages == [{"role": "user", "content": "prepared content with current terms"}]
            assert max_tokens == 30
            events.append("provider")
            return "translated"

        def chat_stream(self, messages, max_tokens, chunk_callback):
            response = self.chat(messages, max_tokens)
            chunk_callback(response)
            return response

    def prepare():
        snapshot = budget.snapshot()
        assert snapshot.in_flight == 0
        assert snapshot.preparing == int(limited)
        events.append("prepare")
        return "prepared content"

    def finalize(prepared):
        snapshot = budget.snapshot()
        assert snapshot.in_flight == int(limited)
        assert snapshot.preparing == 0
        events.append("finalize")
        return [{"role": "user", "content": f"{prepared} with current terms"}]

    store = WorkflowLogStore("plugin.esp", workflow="translation", log_base=tmp_path)
    delegate = LimitedLLMClient(Client(), budget) if limited else Client()
    client = WorkflowLoggingLLMClient(delegate, store)
    request = PreparedLlmRequest(prepare, finalize)
    chunks = []
    if streaming:
        response = client.chat_stream_prepared(request, 30, chunks.append)
        assert chunks == ["translated"]
    else:
        response = client.chat_prepared(request, 30)

    assert response == "translated"
    assert events == ["prepare", "finalize", "provider"]
    content = _content(store)
    assert content.count("[REQUEST TO LLM]") == 1
    assert "prepared content with current terms" in content
    assert content.count("translated") == 1
    assert content.count("[END CALL]") == 1
    assert budget.snapshot().in_flight == budget.snapshot().preparing == 0


def test_split_request_finalization_failure_keeps_log_identity_without_a_partial_prompt(tmp_path):
    def finalize(_prepared):
        raise ValueError("cannot resolve current terms")

    store = WorkflowLogStore("plugin.esp", workflow="translation", log_base=tmp_path)
    provider = MagicMock()
    budget = AiRequestBudget(1)
    client = WorkflowLoggingLLMClient(LimitedLLMClient(provider, budget), store)

    with pytest.raises(ValueError, match="cannot resolve current terms"):
        client.chat_prepared(PreparedLlmRequest(lambda: "prepared", finalize))

    provider.chat.assert_not_called()
    content = _content(store)
    assert "[CALL 001]" in content and "[ERROR]" in content
    assert "[REQUEST TO LLM]" not in content
    assert content.count("[END CALL]") == 1
    assert budget.snapshot().in_flight == budget.snapshot().preparing == 0


def test_logging_and_budget_wrappers_forward_structured_output_directive(tmp_path: Path) -> None:
    schema = LlmOutputSchema(
        "wrapper_result",
        {
            "type": "object",
            "properties": {"value": {"type": "string"}},
            "required": ["value"],
            "additionalProperties": False,
        },
    )
    messages = [attach_structured_output_directive({"role": "user", "content": "prompt"}, schema)]

    class _Client:
        def chat(self, received, max_tokens=0):
            assert max_tokens == 40
            _clean, received_schema = extract_structured_output_directive(received)
            assert received_schema == schema
            return '{"value":"ok"}'

        def cancel(self) -> None:
            pass

    budget = AiRequestBudget(1)
    store = WorkflowLogStore("plugin.esp", workflow="mixed", log_base=tmp_path)
    client = WorkflowLoggingLLMClient(LimitedLLMClient(_Client(), budget), store)

    assert client.chat(messages, 40) == '{"value":"ok"}'
    assert budget.snapshot().in_flight == 0
    assert "_transbridge_structured_output" in _content(store)


def test_preparation_failure_keeps_call_id_logs_metrics_and_releases_budget(tmp_path: Path) -> None:
    class _Client:
        def chat(self, _messages, max_tokens=0):
            raise AssertionError("provider must not be called")

        def cancel(self) -> None:
            pass

    budget = AiRequestBudget(1)
    store = WorkflowLogStore("plugin.esp", workflow="mixed", log_base=tmp_path)
    client = WorkflowLoggingLLMClient(LimitedLLMClient(_Client(), budget), store)

    def fail() -> list[dict]:
        raise ValueError("cannot build prompt")

    with pytest.raises(ValueError, match="cannot build prompt"):
        client.chat_prepared(fail)

    content = _content(store)
    assert "[CALL 001]" in content
    assert "[REQUEST TO LLM]" not in content
    assert '"exception_type": "ValueError"' in content
    assert "cannot build prompt" in content
    assert "[REQUEST BUDGET]" in content
    assert content.count("[END CALL]") == 1
    assert budget.snapshot().in_flight == 0


@pytest.mark.parametrize("prepared", [False, True])
def test_invalid_structured_business_response_is_logged_intact(tmp_path, prepared):
    from transbridge.ai_translator.structured_schemas import PROOFREAD_OUTPUT_SCHEMA

    raw = '{"results":[],"reason":"explanation","api_key":"private-key","token":"private-token"}'

    class Client:
        def chat(self, messages, max_tokens=0):
            return validate_structured_output(raw, PROOFREAD_OUTPUT_SCHEMA)

    budget = AiRequestBudget(1)
    store = WorkflowLogStore("plugin.esp", workflow="polish", log_base=tmp_path)
    client = WorkflowLoggingLLMClient(LimitedLLMClient(Client(), budget), store)
    messages = [{"role": "user", "content": "proofread"}]
    with pytest.raises(LlmStructuredOutputInvalidResponseError) as caught:
        if prepared:
            client.chat_prepared(lambda: messages)
        else:
            client.chat(messages)
    content = _content(store)
    assert "[INVALID RESPONSE FROM LLM]" in content
    assert "explanation" in content
    assert '"unexpected_fields"' in content and '"reason"' in content
    assert raw in content
    assert "explanation" not in str(caught.value)
    assert content.count("[END CALL]") == 1
    assert budget.snapshot().in_flight == 0


def test_provider_error_records_diagnostics_and_redacts_credentials(tmp_path: Path) -> None:
    class _Response:
        status_code = 429
        text = '{"error":"rate limited","api_key":"body-secret","token":"body-token"}'
        headers = {"x-request-id": "req-response", "authorization": "Bearer header-secret"}

    class _ProviderError(RuntimeError):
        status_code = 429
        code = "rate_limit"
        body = {"message": "retry", "api_key": "exception-secret"}
        request_id = "req-exception"
        response = _Response()

    class _Client:
        def chat(self, _messages, max_tokens=0):
            raise _ProviderError("api_key=message-secret Bearer bearer-secret sk-1234567890")

        def cancel(self) -> None:
            pass

    store = WorkflowLogStore("plugin.esp", workflow="mixed", log_base=tmp_path)
    client = WorkflowLoggingLLMClient(_Client(), store)
    messages = [
        {
            "role": "user",
            "content": "Authorization: Bearer prompt-secret sk-abcdefghijk",
        }
    ]

    with pytest.raises(_ProviderError):
        client.chat(messages, 100)

    content = _content(store)
    assert '"exception_type": "_ProviderError"' in content
    assert '"status_code": 429' in content
    assert '"code": "rate_limit"' in content
    assert '"request_id": "req-exception"' in content
    assert '"x-request-id": "req-response"' in content
    assert "rate limited" in content
    assert _ProviderError.__name__ in content
    assert "***REDACTED***" in content
    for secret in (
        "body-secret",
        "body-token",
        "exception-secret",
        "message-secret",
        "bearer-secret",
        "sk-1234567890",
        "header-secret",
    ):
        assert secret not in content
    assert "prompt-secret" not in content
    assert content.count("[END CALL]") == 1


@pytest.mark.parametrize("streaming", [False, True])
def test_business_request_response_and_chunks_are_preserved(tmp_path, streaming):
    text = "password: swordfish; token=questreward; sk-abcdefghijk; C:\\mods\\quest.esp"

    class Client:
        def chat(self, messages, max_tokens=0):
            assert messages[0]["content"] == text
            return text

        def chat_stream(self, messages, max_tokens, chunk_callback):
            assert messages[0]["content"] == text
            for chunk in ("password: ", text[len("password: ") :]):
                chunk_callback(chunk)
            return text

    store = WorkflowLogStore("plugin.esp", workflow="mixed", log_base=tmp_path)
    client = WorkflowLoggingLLMClient(Client(), store)
    messages = [{"role": "user", "content": text}]
    chunks = []
    actual = client.chat_stream(messages, 100, chunks.append) if streaming else client.chat(messages)
    assert actual == text
    if streaming:
        assert "".join(chunks) == text
    content = _content(store)
    assert text in content
    assert "***REDACTED***" not in content


def test_workflow_technical_errors_hide_known_opaque_credential(tmp_path):
    class Client:
        def __init__(self):
            self._api_key = "opaque-service-canary"

        def chat(self, messages, max_tokens=0):
            raise RuntimeError(f"SDK rejected {self._api_key}")

    store = WorkflowLogStore("plugin.esp", workflow="mixed", log_base=tmp_path)
    client = WorkflowLoggingLLMClient(LimitedLLMClient(Client(), AiRequestBudget(1)), store)
    with pytest.raises(RuntimeError):
        client.chat([{"role": "user", "content": "business data"}])
    assert "opaque-service-canary" not in _content(store)


def test_validation_diagnostics_retain_business_values(tmp_path):
    class BusinessValidationError(RuntimeError):
        raw_response = '{"token":"password: swordfish"}'
        validation_details = {"original": "password: swordfish", "token": "questreward"}

    class Client:
        def chat(self, messages, max_tokens=0):
            raise BusinessValidationError("invalid output shape")

    store = WorkflowLogStore("plugin.esp", workflow="mixed", log_base=tmp_path)
    client = WorkflowLoggingLLMClient(Client(), store)
    with pytest.raises(BusinessValidationError):
        client.chat([{"role": "user", "content": "business data"}])
    content = _content(store)
    assert BusinessValidationError.raw_response in content
    assert '"original": "password: swordfish"' in content
    assert '"token": "questreward"' in content


@pytest.mark.parametrize("max_tokens", [0, -1])
def test_anthropic_output_limit_is_captured_in_the_call_log(tmp_path: Path, monkeypatch, max_tokens):
    sdk = MagicMock()
    sdk.messages.create.return_value = SimpleNamespace(content=[SimpleNamespace(type="text", text="translated")])
    monkeypatch.setattr(AnthropicClient, "_make_client", lambda _self: sdk)
    with closing(AnthropicClient("test", "test-model")) as delegate:
        store = WorkflowLogStore("plugin.esp", workflow="mixed", log_base=tmp_path)
        client = WorkflowLoggingLLMClient(delegate, store)
        messages = [{"role": "user", "content": "prompt"}]
        if max_tokens == 0:
            assert client.chat(messages, max_tokens) == "translated"
            assert sdk.messages.create.call_args.kwargs["max_tokens"] == TRANSLATION_OUTPUT_TOKENS
        else:
            with pytest.raises(ValueError, match="max_tokens"):
                client.chat(messages, max_tokens)
            sdk.messages.create.assert_not_called()

    content = _content(store)
    assert "[REQUEST TO LLM]" in content
    assert content.count("[END CALL]") == 1
    if max_tokens < 0:
        assert '"exception_type": "ValueError"' in content
        assert "max_tokens" in content
    else:
        assert "translated" in content


@pytest.mark.parametrize("response", ["", "   "])
def test_empty_successful_response_is_explicitly_classified(tmp_path: Path, response: str) -> None:
    class _Client:
        def chat(self, _messages, max_tokens=0):
            return response

        def cancel(self) -> None:
            pass

    store = WorkflowLogStore("plugin.esp", workflow="mixed", log_base=tmp_path)
    client = WorkflowLoggingLLMClient(_Client(), store)

    assert client.chat([{"role": "user", "content": "prompt"}]) == response

    content = _content(store)
    assert "[EMPTY RESPONSE]" in content
    assert "empty successful response" in content
    assert content.count("[END CALL]") == 1


def test_concurrent_providers_replay_real_parameters_and_salvage_from_group(tmp_path, monkeypatch):
    entry = {
        "entry_key": {"namespace": "plugin", "local_key": "item"},
        "original": "Hello {name}",
        "current_translation": "你好 {name}",
        "terms": {"hello": "您好"},
    }
    request = [
        {"role": "system", "content": "You proofread translations for a game"},
        {"role": "user", "content": json.dumps({"entries": [entry]}, ensure_ascii=False)},
    ]
    response = json.dumps(
        {"results": [{"entry_key": entry["entry_key"], "final_translation": "您好 {name}"}]}, ensure_ascii=False
    )
    claude = MagicMock()
    claude.messages.create.return_value = SimpleNamespace(content=[SimpleNamespace(type="text", text=response)])
    openai = MagicMock()
    openai.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="pass"))]
    )
    monkeypatch.setattr(AnthropicClient, "_make_client", lambda _: claude)
    monkeypatch.setattr(OpenAICompatibleClient, "_make_client", lambda _: openai)
    store = WorkflowLogStore("测试.esp", workflow="校对", run_id="run-id", log_base=tmp_path)
    with (
        closing(AnthropicClient("first-credential", "claude")) as a,
        closing(OpenAICompatibleClient("second-credential", "https://example.invalid", "gpt")) as b,
        closing(store),
        ThreadPoolExecutor(max_workers=2) as workers,
    ):
        first = WorkflowLoggingLLMClient(a, store, channel_prefix="proofread_call")
        second = WorkflowLoggingLLMClient(b, store, channel_prefix="arbitration_call")
        f1 = workers.submit(first.chat, request)
        f2 = workers.submit(second.chat, [{"role": "user", "content": "另一项"}], 123)
        assert f1.result() == response and f2.result() == "pass"
    shutdown_logs()
    directory = Path(store.log_dir)
    assert directory.parent == tmp_path / "translation"
    requests = dict(read_requests(directory))
    calls = {event["channel"]: event["call_id"] for event in read_events(directory) if event["kind"] == "response"}
    assert requests[calls["proofread_call_001"]] == claude.messages.create.call_args.kwargs
    assert requests[calls["arbitration_call_001"]] == openai.chat.completions.create.call_args.kwargs
    log = directory / "proofread_call_001.log"
    assert "You proofread" not in log.read_text(encoding="utf-8")
    assert "You proofread" in read_log_tail(str(log), 1024**2)
    assert recover_proofread_logs(directory)["entries"][0]["candidate"] == "您好 {name}"
    assert "您好 {name}" not in (directory / "events.jsonl").read_text(encoding="utf-8")
    assert set(json.loads((directory / "summary.log").read_text(encoding="utf-8"))["files"]) == {
        "events.jsonl",
        "proofread_call_001.log",
        "arbitration_call_001.log",
    }


def test_workflow_stream_interruption_records_complete_fragments_without_exposing_split_key(tmp_path, monkeypatch):
    def chunks():
        for value in ("token=quest ", "cli-", "secret"):
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=value))])
        raise RuntimeError("offline")

    sdk = MagicMock()
    sdk.chat.completions.create.return_value.__enter__.return_value = chunks()
    monkeypatch.setattr(OpenAICompatibleClient, "_make_client", lambda _: sdk)
    store = WorkflowLogStore("plugin.esp", workflow="translate", log_base=tmp_path)
    received = []
    with closing(OpenAICompatibleClient("cli-secret", "https://example.invalid", "gpt")) as provider, closing(store):
        client = WorkflowLoggingLLMClient(provider, store)
        with pytest.raises(RuntimeError, match="offline"):
            client.chat_stream([{"role": "user", "content": "cli-secret"}], 123, received.append)
    shutdown_logs()
    assert received == ["token=quest ", "cli-", "secret"]
    directory = Path(store.log_dir)
    content = (directory / "llm_call_001.log").read_text(encoding="utf-8")
    assert content.count("token=quest") == 1
    assert "cli-" not in content and "cli-" not in (directory / "events.jsonl").read_text(encoding="utf-8")
    response = next(event for event in read_events(directory) if event["kind"] == "response")
    assert response["status"] == "interrupted" and response["chunk_lengths"] == [len(part) for part in received]


def test_native_structured_error_keeps_prevalidation_text_once_and_only_in_its_channel(tmp_path, monkeypatch, caplog):
    schema = LlmOutputSchema("value", {"type": "object", "additionalProperties": False})
    message = attach_structured_output_directive({"role": "user", "content": "translate"}, schema)
    raw = '  {"result":"private-response",'
    sdk = MagicMock()
    sdk.responses.create.return_value = SimpleNamespace(status="completed", output_text=raw, output=[])
    monkeypatch.setattr(OpenAICompatibleClient, "_make_client", lambda _: sdk)
    store = WorkflowLogStore("plugin.esp", workflow="translate", log_base=tmp_path)
    with closing(OpenAICompatibleClient("credential", "https://example.invalid", "gpt")) as provider, closing(store):
        client = WorkflowLoggingLLMClient(provider, store)
        with pytest.raises(LlmStructuredOutputInvalidResponseError):
            client.chat([message])
    shutdown_logs()
    directory = Path(store.log_dir)
    channel = (directory / "llm_call_001.log").read_text(encoding="utf-8")
    assert "[INVALID RESPONSE FROM LLM]" in channel and channel.count(raw) == 1
    assert "private-response" not in caplog.text
    assert "private-response" not in (directory / "events.jsonl").read_text(encoding="utf-8")
    response = next(event for event in read_events(directory) if event["kind"] == "response")
    assert response["status"] == "invalid"
    assert dict(read_requests(directory))[response["call_id"]] == sdk.responses.create.call_args.kwargs
