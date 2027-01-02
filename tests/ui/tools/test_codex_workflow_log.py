"""Verify Codex answer visibility on disk independently of translation commit timing."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from pathlib import Path
from threading import Barrier, Event
import time
from types import SimpleNamespace

import pytest

from transbridge.application.local_logs import read_events, read_requests, shutdown_logs
from transbridge.application.security.diagnostic_logging import diagnostic_credentials
from transbridge.application.translation.ai_request_budget import AiRequestBudget, AiRequestCancelledError
from transbridge.infra.codex_app_server import client as codex
from transbridge.infra.codex_workflow_log import codex_workflow_log
from transbridge.infra.limited_llm_client import LimitedLLMClient
from transbridge.infra.llm_call_log import workflow_channel
from transbridge.infra.llm_structured_outputs import (
    LlmStructuredOutputInvalidResponseError,
    LlmStructuredOutputTruncatedError,
)
from transbridge.ui.tools.ai_translator.llm_log_reader import read_log_tail
from transbridge.ui.tools.ai_translator.workflow_log_store import WorkflowLogStore
from transbridge.ui.tools.ai_translator.workflow_logging_client import WorkflowLoggingLLMClient


def _client(monkeypatch, store, respond):
    """Only substitute the model session, preserving the real provider's callback policy."""
    monkeypatch.setattr(
        codex, "open_session", lambda **_: nullcontext(SimpleNamespace(model="synthetic", effort="low"))
    )
    monkeypatch.setattr(codex, "_turn", lambda session, text, schema, callback: respond(callback, text))
    return WorkflowLoggingLLMClient(LimitedLLMClient(codex.CodexClient(), AiRequestBudget(2)), store)


def _request(content="test"):
    return [{"role": "user", "content": content}]


@pytest.mark.parametrize(("stream", "limit"), [(True, 0), (False, 0), (True, 200)])
def test_log_reader_sees_first_delta_before_model_finishes(tmp_path, monkeypatch, stream, limit):
    ready, finish = Event(), Event()
    received = []

    def respond(send, _prompt):
        send("第一段")
        ready.set()
        assert finish.wait(5)
        send("第二段")
        return "第一段第二段"

    store = WorkflowLogStore("plugin.esp", workflow="translation", log_base=tmp_path)
    directory = Path(store.log_dir)
    log = directory / "llm_call_001.log"
    with closing(store), ThreadPoolExecutor(1) as workers:
        client = _client(monkeypatch, store, respond)
        if stream:
            future = workers.submit(client.chat_stream_prepared, _request, limit, received.append)
        else:
            future = workers.submit(client.chat, _request(), limit)
        try:
            assert ready.wait(2)
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                if log.exists() and "第一段" in read_log_tail(str(log), 65536):
                    break
                time.sleep(0.01)
            partial = read_log_tail(str(log), 65536)
            assert "[RESPONSE FROM LLM]\n第一段" in partial and "[END CALL]" not in partial
            assert received == (["第一段"] if stream and not limit else [])
            assert not future.done()
        finally:
            finish.set()
        assert future.result() == "第一段第二段"
    shutdown_logs()
    text = log.read_text(encoding="utf-8")
    assert text.count("[REQUEST TO LLM]") == text.count("[RESPONSE FROM LLM]") == text.count("[END CALL]") == 1
    assert text.count("第一段第二段") == 1
    expected = ["第一段第二段"] if limit else ["第一段", "第二段"]
    assert received == (expected if stream else [])
    requests = dict(read_requests(directory))
    response = next(item for item in read_events(directory) if item["kind"] == "response")
    assert response["status"] == "completed" and response["chunk_lengths"] == [3, 3]
    assert requests[response["call_id"]] == {
        "model": "synthetic",
        "reasoning_effort": "low",
        "max_tokens": limit,
        "messages": _request(),
    }
    assert "第一段" not in (directory / "events.jsonl").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (RuntimeError("service error"), "interrupted"),
        (AiRequestCancelledError("cancelled"), "cancelled"),
        (LlmStructuredOutputInvalidResponseError("invalid", raw_response="partial"), "invalid"),
    ],
)
def test_error_does_not_repeat_or_lose_delivered_chunks(tmp_path, monkeypatch, error, status):
    def respond(send, _prompt):
        send("partial")
        raise error

    store = WorkflowLogStore("plugin.esp", workflow="translation", log_base=tmp_path)
    directory = Path(store.log_dir)
    with closing(store), pytest.raises(type(error)) as caught:
        _client(monkeypatch, store, respond).chat_stream(_request(), 0, lambda _: None)
    assert caught.value is error
    shutdown_logs()
    text = (directory / "llm_call_001.log").read_text(encoding="utf-8")
    assert text.count("partial") == text.count("[END CALL]") == 1
    response = next(item for item in read_events(directory) if item["kind"] == "response")
    assert response["status"] == status and response["chunk_lengths"] == [7]


def test_concurrent_interleaved_fragments_stay_in_their_channels(tmp_path, monkeypatch):
    sync = Barrier(2, timeout=3)

    def respond(send, prompt):
        send(prompt + "-one")
        sync.wait()
        send(prompt + "-two")
        return f"{prompt}-one{prompt}-two"

    store = WorkflowLogStore("plugin.esp", workflow="translation", log_base=tmp_path)
    with closing(store), ThreadPoolExecutor(2) as workers:
        client = _client(monkeypatch, store, respond)
        results = list(workers.map(lambda text: client.chat(_request(text)), ("alpha", "beta")))
    shutdown_logs()
    texts = [path.read_text(encoding="utf-8") for path in Path(store.log_dir).glob("llm_call_*.log")]
    assert len(texts) == 2
    for text in texts:
        assert sum(answer in text for answer in results) == 1


def test_split_credentials_not_on_disk_even_during_failure(tmp_path, monkeypatch):
    text = (
        "token=quest password: swordfish\n"
        "Authorization: Bearer auth-canary\n"
        "Set-Cookie: cookie-canary\n"
        "X-Api-Key: header-canary\n"
        "Bearer bearer-canary\n"
        "https://example.invalid/path?token=url-canary\n"
        "group-canary scope-canary"
    )
    store = WorkflowLogStore("plugin.esp", workflow="translation", log_base=tmp_path)
    store.group.protect_credentials("group-canary", "group-")
    directory = Path(store.log_dir)

    def respond(send, _prompt):
        for char in text:
            send(char)
        raise RuntimeError("offline")

    received = []
    with closing(store), diagnostic_credentials("scope-canary"), pytest.raises(RuntimeError, match="offline"):
        _client(monkeypatch, store, respond).chat_stream(_request("group-canary"), 0, received.append)
    shutdown_logs()
    assert "".join(received) == text
    content = (directory / "llm_call_001.log").read_text(encoding="utf-8")
    assert "token=quest password: swordfish" in content
    assert "canary" not in content and "canary" not in (directory / "events.jsonl").read_text(encoding="utf-8")
    assert content.count("***REDACTED***") == 7


def test_log_preserves_raw_answer_when_explicit_output_limit_blocks_business_callback(tmp_path, monkeypatch):
    raw = "a long answer that cannot be accepted"

    def respond(send, _prompt):
        send(raw[:8])
        send(raw[8:])
        return raw

    store = WorkflowLogStore("plugin.esp", workflow="translation", log_base=tmp_path)
    with closing(store), pytest.raises(LlmStructuredOutputTruncatedError):
        _client(monkeypatch, store, respond).chat_stream(_request(), 1, pytest.fail)
    shutdown_logs()
    directory = Path(store.log_dir)
    text = (directory / "llm_call_001.log").read_text(encoding="utf-8")
    assert text.count(raw) == 1 and "[ERROR]" in text
    response = next(item for item in read_events(directory) if item["kind"] == "response")
    assert response["status"] == "invalid" and response["chunk_lengths"] == [8, len(raw) - 8]


def test_live_log_excludes_reasoning_and_unrelated_events_and_adds_only_missing_suffix(tmp_path, monkeypatch):
    def event(method, **params):
        return {"method": method, "params": {"threadId": "thread", "turnId": "turn", **params}}

    answer = {"id": "id", "type": "agentMessage", "phase": "final_answer"}
    events = iter([
        event("item/reasoning/textDelta", delta="hidden-thought"),
        event("item/started", item={**answer, "id": "other", "phase": "commentary"}),
        event("item/agentMessage/delta", itemId="other", delta="hidden-progress"),
        event("item/started", item=answer),
        event("item/agentMessage/delta", itemId="id", threadId="another", delta="hidden-other"),
        event("item/agentMessage/delta", itemId="id", delta="hello"),
        event("item/completed", item={**answer, "text": "hello!"}),
        event("turn/completed", turn={"id": "turn", "status": "completed"}),
    ])
    rpc = SimpleNamespace(call=lambda *_: {"turn": {"id": "turn"}}, receive=lambda: next(events))
    session = SimpleNamespace(rpc=rpc, thread_id="thread", model="synthetic", effort=None)
    monkeypatch.setattr(codex, "open_session", lambda **_: nullcontext(session))
    store = WorkflowLogStore("plugin.esp", workflow="translation", log_dir=tmp_path)
    with closing(store):
        client = WorkflowLoggingLLMClient(codex.CodexClient(), store)
        assert client.chat(_request()) == "hello!"
    text = (tmp_path / "llm_call_001.log").read_text(encoding="utf-8")
    assert text.count("hello") == text.count("hello!") == 1 and "hidden" not in text
    assert "[REQUEST ID]" not in text and "max_tokens=0" in text


def test_log_failure_does_not_break_callback_or_emit_remaining_unprotected_text(caplog):
    received, writes = [], []

    def fail_write(text):
        writes.append(text)
        raise OSError("sensitive exception detail")

    with (
        workflow_channel(fail_write),
        codex_workflow_log(_request(), 0, received.append, model="test", effort="low") as send,
    ):
        send("one")
        send("two")
    assert received == ["one", "two"] and len(writes) == 1
    assert "Codex workflow log incomplete" in caplog.text
    assert "sensitive exception detail" not in caplog.text


def test_no_workflow_log_keeps_direct_callback_even_with_closed_channel():
    def broken(_chunk):
        raise RuntimeError("callback failed")

    with (
        pytest.raises(RuntimeError, match="callback failed"),
        codex_workflow_log(_request(), 0, broken, model="test", effort="low") as send,
    ):
        assert send is broken
        send("visible")
