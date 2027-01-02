"""Provider-level tests. Only the stdio peer is replaced."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace

import pytest

from transbridge.ai_translator.structured_schemas import TRANSLATION_OUTPUT_SCHEMA
from transbridge.application.preflight.ai import AiPreflightCode, preflight_ai_run
from transbridge.application.translation.ai_request_budget import AiRequestBudget, AiRequestCancelledError
from transbridge.config.llm import LLMConfig
from transbridge.infra.codex_app_server import CodexClient, CodexModel, list_models, session
from transbridge.infra.codex_app_server.rpc import CodexRpcError, UnsupportedRpc
from transbridge.infra.limited_llm_client import LimitedLLMClient
from transbridge.infra.llm_client import create_llm_client
from transbridge.infra.llm_reasoning import ReasoningIntent, with_reasoning_intent
from transbridge.infra.llm_structured_outputs import (
    LlmStructuredOutputInvalidResponseError,
    LlmStructuredOutputTruncatedError,
    attach_structured_output_directive,
)


def _input(value):
    return [{"role": "user", "content": value}]


def _catalog_model(name, *, default=False):
    return {
        "model": name,
        "isDefault": default,
        "defaultReasoningEffort": "medium",
        "supportedReasoningEfforts": [{"reasoningEffort": level} for level in ("low", "medium")],
    }


@pytest.fixture
def server(monkeypatch):
    state = SimpleNamespace(
        processes=[], account={"type": "chatgpt"}, result={}, first_error=None, wait=None, started=Event()
    )

    class Peer:
        def __init__(self, *, command, cwd, env, timeout, cancelled):
            self.command, self.cwd, self.env = command, Path(cwd), env
            self.cancelled = cancelled
            self.history = {}
            self.calls = []
            self.interrupted = self.closed = False
            self.exited = Event()
            state.processes.append(self)
            self.thread_id = f"thread-{len(state.processes)}"

        def __enter__(self):
            assert self.cwd.is_dir() and not list(self.cwd.iterdir())
            return self

        def __exit__(self, *_args):
            self.closed = True
            self.exited.set()

        def is_alive(self):
            return not self.closed

        def begin_request(self, *, timeout, cancelled):
            self.cancelled = cancelled

        def call(self, method, params):
            self.history[method] = params
            self.calls.append((method, params))
            if self.command[0] == "desktop" and state.first_error and state.first_error[0] == method:
                raise state.first_error[1]
            if method == "initialize":
                assert params["capabilities"]["experimentalApi"]
                return {}
            if method == "account/read":
                assert params == {"refreshToken": False}
                return {"account": state.account}
            if method == "model/list":
                if "cursor" not in params:
                    return {"data": [{**_catalog_model("hidden"), "hidden": True}], "nextCursor": "next"}
                assert params["cursor"] == "next"
                return {"data": [_catalog_model("synthetic", default=True)]}
            if method == "thread/start":
                self.thread_id = f"{self.thread_id}-new"
                return {
                    "thread": {"id": self.thread_id, "ephemeral": True, "environments": []},
                    "isolatedDynamicTools": True,
                    "sandbox": {"type": "readOnly", "networkAccess": False},
                    "instructionSources": [],
                    "approvalPolicy": "never",
                    "modelProvider": "openai",
                    "model": "synthetic",
                    **state.result,
                }
            if method == "thread/unsubscribe":
                assert params == {"threadId": self.thread_id}
                return {"status": "unsubscribed"}
            assert method == "turn/start" and params["threadId"] == self.thread_id
            text = params["input"][0]["text"]
            answer = getattr(state, "answer", text)
            item = {"type": "agentMessage", "id": "i", "phase": "final_answer"}
            self.events = iter([
                ("item/started", {"item": item}),
                ("item/agentMessage/delta", {"itemId": "i", "delta": answer[:2]}),
                ("item/completed", {"item": {**item, "text": answer}}),
                ("turn/completed", {"turn": {"id": "t", "status": "completed"}}),
            ])
            return {"turn": {"id": "t"}}

        def notify(self, method):
            assert method == "initialized"

        def receive(self):
            state.started.set()
            if state.wait:
                state.wait(self.cancelled)
            if self.cancelled.is_set():
                raise AiRequestCancelledError("cancelled")
            method, details = next(self.events)
            return {"method": method, "params": {"threadId": self.thread_id, "turnId": "t", **details}}

        def interrupt(self, thread_id, turn_id):
            assert (thread_id, turn_id) == (self.thread_id, "t")
            self.interrupted = True

    monkeypatch.setattr(session, "cli_candidates", lambda: ("desktop", "standalone"))
    monkeypatch.setattr(session, "CodexRpc", Peer)
    yield state
    for peer in state.processes:
        assert peer.closed and not peer.cwd.exists()


def test_catalog_does_not_run_a_turn(server):
    assert list_models() == (CodexModel("synthetic", True, ("low", "medium"), "medium"),)
    assert len(server.processes) == 1
    assert "turn/start" not in server.processes[0].history


def test_subscription_only_factory_and_turn_schema(server, monkeypatch):
    config = LLMConfig(provider="codex", model="synthetic", api_key="private-api", base_url="https://private.invalid")
    for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "TRANSBRIDGE_LLM_API_KEY", "CODEX_THREAD_ID"):
        monkeypatch.setenv(key, "private-env")
    client = with_reasoning_intent(create_llm_client(config), config, ReasoningIntent.PREFER_DIRECT)
    messages = [
        {"role": "system", "content": "first"},
        {"role": "system", "content": "second"},
        attach_structured_output_directive(_input("original")[0], TRANSLATION_OUTPUT_SCHEMA),
    ]
    server.answer = '{"results":[]}'
    chunks = []
    assert client.chat_stream(messages, 0, chunks.append) == server.answer
    assert chunks == [server.answer[:2], server.answer[2:]]
    (peer,) = server.processes
    assert peer.command[:3] == ["desktop", "app-server", "--stdio"]
    assert "private-env" not in peer.env.values()
    assert "private" not in repr((peer.command, peer.history))
    thread = peer.history["thread/start"]
    assert thread["developerInstructions"].startswith("first\n\nsecond\n")
    assert "direct answer" in thread["developerInstructions"]
    assert "model/list" not in peer.history
    assert "model" not in thread and "config" not in thread
    assert thread["ephemeral"] and thread["isolatedDynamicTools"] and thread["dynamicTools"] == []
    assert thread["environments"] == [] and thread["approvalPolicy"] == "never" and thread["sandbox"] == "read-only"
    assert not thread["allowProviderModelFallback"] and thread["modelProvider"] == "openai"
    turn = peer.history["turn/start"]
    assert {"model", "effort", "serviceTier", "serviceTierForTurn"}.isdisjoint(turn)
    assert turn["input"] == [{"type": "text", "text": "original"}]
    assert turn["outputSchema"] == TRANSLATION_OUTPUT_SCHEMA.schema
    server.answer = '{"wrong":[]}'
    with pytest.raises(LlmStructuredOutputInvalidResponseError):
        client.chat(messages)


@pytest.mark.parametrize("account", [None, {"type": "apiKey"}, {"type": "unknown"}])
def test_rejects_non_chatgpt_without_replaying_or_inference(server, account):
    server.account = account
    with pytest.raises(RuntimeError, match="ChatGPT"):
        CodexClient().chat(_input("private"))
    (peer,) = server.processes
    assert "private" not in repr(peer.history)
    assert "thread/start" not in peer.history


@pytest.mark.parametrize(
    "result",
    [
        {"isolatedDynamicTools": False},
        {"thread": {"id": "x", "ephemeral": True, "environments": [{}]}},
        {"thread": {"id": "x", "ephemeral": True, "environments": [], "turns": [{"id": "old"}]}},
        {"instructionSources": ["AGENTS.md"]},
        {"approvalPolicy": "on-request"},
        {"sandbox": {"type": "readOnly", "networkAccess": True}},
        {"modelProvider": "other"},
        {"model": ""},
        {"model": None},
    ],
)
def test_requires_positive_confirmation_of_isolation(server, result):
    server.result = result
    with pytest.raises(RuntimeError):
        CodexClient().chat(_input("private"))
    assert all("turn/start" not in peer.history for peer in server.processes)


@pytest.mark.parametrize(
    ("method", "error"),
    [
        ("initialize", CodexRpcError("cannot start")),
        ("initialize", TimeoutError()),
        ("thread/start", UnsupportedRpc("unsupported params")),
    ],
)
def test_only_falls_back_to_another_cli_for_startup_or_protocol(server, method, error):
    server.first_error = (method, error)
    with closing(CodexClient()) as client:
        assert client.chat(_input("hello")) == "hello"
    desktop, standalone = server.processes
    assert desktop.command[0] == "desktop" and "turn/start" not in desktop.history
    assert standalone.command[0] == "standalone" and "turn/start" in standalone.history


@pytest.mark.parametrize("method", ["account/read", "thread/start", "turn/start"])
def test_no_fallback_on_service_error_or_after_turn_sent(server, method):
    server.first_error = (method, UnsupportedRpc("schema") if method == "turn/start" else CodexRpcError("failure"))
    with pytest.raises(CodexRpcError):
        CodexClient().chat(_input("hello"))
    assert len(server.processes) == 1


def test_agent_can_select_a_model_outside_the_visible_catalog(server, monkeypatch):
    server.result = {"model": "local-preference", "reasoningEffort": "medium"}
    with session.open_session(cancelled=Event(), timeout=30) as actual:
        assert (actual.model, actual.effort) == ("local-preference", "medium")
    with closing(CodexClient()) as client:
        assert client.chat(_input("hi")) == "hi"
    monkeypatch.setattr(session, "cli_candidates", tuple)
    with pytest.raises(RuntimeError, match="PATH"):
        list_models()
    assert len(server.processes) == 2


def test_reasoning_is_a_request_scoped_hint_only(server):
    client = CodexClient()
    low = with_reasoning_intent(client, None, ReasoningIntent.PREFER_LOW)
    assert low.chat(_input("a")) == "a"
    assert client.chat(_input("b")) == "b"
    (peer,) = server.processes
    starts = [params for method, params in peer.calls if method == "thread/start"]
    assert "Prefer low reasoning" in starts[0]["developerInstructions"]
    assert "Prefer low reasoning" not in starts[1]["developerInstructions"]
    assert all("effort" not in params for _, params in peer.calls)
    client.close()
    direct = CodexModel("synthetic", False, ("none", "high"), "high")
    assert direct.effort_for(ReasoningIntent.PREFER_DIRECT) == direct.effort_for(ReasoningIntent.PREFER_LOW) == "none"
    assert direct.effort_for(ReasoningIntent.INHERIT) == "high"


def test_reuse_initializes_once_but_resets_each_text_context_and_checks_login(server):
    with closing(CodexClient()) as client:
        first_task = Event()
        assert (
            client.with_cancel_event(first_task).chat([
                {"role": "system", "content": "first instruction"},
                *_input("earlier"),
            ])
            == "earlier"
        )
        first_task.set()
        assert client.chat(_input("second")) == "second"
        (peer,) = server.processes
        starts = [params for method, params in peer.calls if method == "thread/start"]
        turns = [params for method, params in peer.calls if method == "turn/start"]
        ends = [params["threadId"] for method, params in peer.calls if method == "thread/unsubscribe"]
        assert len(ends) == len(set(ends)) == 2 and ends == [turn["threadId"] for turn in turns]
        assert starts[0]["cwd"] != starts[1]["cwd"]
        assert all(not Path(start["cwd"]).exists() and start["ephemeral"] for start in starts)
        assert "first instruction" not in repr(starts[1])
        assert turns[1]["input"] == [{"type": "text", "text": "second"}]
        assert not peer.closed and peer.cwd.exists()
        assert sum(method == "initialize" for method, _ in peer.calls) == 1
        assert sum(method == "account/read" for method, _ in peer.calls) == 2
        server.account = {"type": "apiKey"}
        with pytest.raises(RuntimeError, match="ChatGPT"):
            client.chat(_input("must not send"))
        assert peer.closed and "must not send" not in repr(peer.calls)


def test_duplicate_thread_rejected_before_turn_and_next_call_starts_clean(server):
    with closing(CodexClient()) as client:
        client.chat(_input("first"))
        (peer,) = server.processes
        server.result = {"thread": {"id": peer.thread_id, "ephemeral": True, "environments": []}}
        with pytest.raises(RuntimeError, match="已使用"):
            client.chat(_input("private second"))
        assert "private second" not in repr(peer.calls) and peer.closed
        server.result = {}
        assert client.chat(_input("new")) == "new"
        assert len(server.processes) == 2


def test_unsubscribe_failure_keeps_valid_answer_without_replay(server):
    server.first_error = ("thread/unsubscribe", UnsupportedRpc("unsupported"))
    with closing(CodexClient()) as client:
        assert client.chat(_input("one")) == "one"
        assert client.chat(_input("two")) == "two"
        assert len(server.processes) == 2 and all(peer.closed for peer in server.processes)
        assert all(sum(m == "turn/start" for m, _ in peer.calls) == 1 for peer in server.processes)


def test_warm_transport_failure_never_replays_turn(server):
    with closing(CodexClient()) as client:
        assert client.chat(_input("cold")) == "cold"
        server.first_error = ("turn/start", TimeoutError("late response"))
        with pytest.raises(TimeoutError):
            client.chat(_input("failed"))
        (peer,) = server.processes
        assert peer.closed and sum(m == "turn/start" for m, _ in peer.calls) == 2
        server.first_error = None
        assert client.chat(_input("fresh")) == "fresh" and len(server.processes) == 2


def test_idle_process_expiry_and_dead_server_before_checkout(server, monkeypatch):
    from transbridge.infra.codex_app_server import client as provider
    from transbridge.infra.codex_app_server.pool import CodexProcessPool

    monkeypatch.setattr(provider, "CodexProcessPool", lambda: CodexProcessPool(idle_seconds=0.1))
    with closing(CodexClient()) as client:
        assert client.chat(_input("first")) == "first"
        (peer,) = server.processes
        assert peer.exited.wait(3)
        assert client.chat(_input("second")) == "second"
        server.processes[1].closed = True
        assert client.chat(_input("third")) == "third"
        assert len(server.processes) == 3


def test_cancel_one_request_view_does_not_discard_peer_turn(server):
    task, release = Event(), Event()
    with closing(CodexClient()) as client, ThreadPoolExecutor(2) as workers:

        def wait(cancelled):
            if cancelled.task is task:
                release.wait(3)

        server.wait = wait
        pending = workers.submit(client.with_cancel_event(task).chat, _input("cancel me"))
        assert server.started.wait(3)
        assert client.chat(_input("keep")) == "keep"
        task.set()
        release.set()
        with pytest.raises(AiRequestCancelledError):
            pending.result(timeout=3)
        assert client.chat(_input("reuse")) == "reuse"
        cancelled, healthy = server.processes
        assert cancelled.interrupted and cancelled.closed
        assert not healthy.interrupted and not healthy.closed
        assert "cancel me" not in repr(healthy.calls)


def test_no_idle_timer_means_no_orphan_and_no_replay(server, monkeypatch):
    def unavailable(self):
        raise RuntimeError("thread unavailable")

    monkeypatch.setattr("transbridge.infra.codex_app_server.pool.Timer.start", unavailable)
    with closing(CodexClient()) as client:
        assert client.chat(_input("keep result")) == "keep result"
        (peer,) = server.processes
        assert peer.closed and sum(m == "turn/start" for m, _ in peer.calls) == 1


def test_third_request_can_stop_while_the_two_connections_are_busy(server):
    release = Event()
    busy = Barrier(3, timeout=5)

    def wait(cancelled):
        if not release.is_set():
            busy.wait()
            release.wait(5)

    server.wait = wait
    with closing(CodexClient()) as client, ThreadPoolExecutor(3) as workers:
        active = [workers.submit(client.chat, _input(text)) for text in ("first", "second")]
        try:
            busy.wait()
            stop = Event()
            pending = workers.submit(client.with_cancel_event(stop).chat, _input("never sent"))
            stop.set()
            with pytest.raises(AiRequestCancelledError):
                pending.result(timeout=3)
            assert len(server.processes) == 2
        finally:
            release.set()
        assert [f.result(timeout=3) for f in active] == ["first", "second"]
        client.release_idle()
        assert all(p.closed for p in server.processes)
        assert client.chat(_input("next run")) == "next run"


def test_concurrent_calls_are_isolated(server):
    client = CodexClient()
    barrier = Barrier(2, timeout=3)
    server.wait = lambda _: barrier.wait()
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(client.chat, [_input("apple"), _input("pear")])) == ["apple", "pear"]
    first, second = server.processes
    assert first.thread_id != second.thread_id and first.cwd != second.cwd
    for peer in server.processes:
        assert ("apple" in repr(peer.history)) != ("pear" in repr(peer.history))


@pytest.mark.parametrize("cancel", ["task", "client", "close"])
def test_cancel_active_nonstreaming_call_interrupts_and_releases_budget(server, cancel):
    task, release = Event(), Event()
    server.wait = lambda _: release.wait(3)
    base = CodexClient()
    client = LimitedLLMClient(
        base.with_reasoning_intent(ReasoningIntent.PREFER_DIRECT), AiRequestBudget(1), cancel_event=task
    )
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(client.chat, _input("term"))
        assert server.started.wait(3)
        {"task": task.set, "client": client.cancel, "close": base.close}[cancel]()
        release.set()
        with pytest.raises(AiRequestCancelledError):
            future.result(timeout=3)
    (peer,) = server.processes
    assert peer.interrupted and client.budget.snapshot().in_flight == 0
    if cancel == "close":
        with pytest.raises(RuntimeError, match="closed"):
            client.chat(_input("closed"))
    else:
        assert base.chat(_input("next")) == "next"
        base.close()


def test_callback_failure_interrupts_turn_and_discards_result(server):
    def broken(_text):
        raise ValueError("callback")

    with pytest.raises(ValueError, match="callback"):
        CodexClient().chat_stream(_input("hello"), 0, broken)
    assert server.processes[0].interrupted


def test_text_only_with_local_output_cap(server):
    client = CodexClient()
    for invalid in ([], _input(" "), _input([]), [{"role": "assistant", "content": "earlier"}]):
        with pytest.raises(ValueError):
            client.chat(invalid)
    with pytest.raises(ValueError, match="纯文本"):
        client.chat([{"role": "user", "content": "hello", "tool_calls": [{"id": "call"}]}])
    assert not server.processes
    with pytest.raises(LlmStructuredOutputTruncatedError):
        client.chat_stream(_input("too long"), 1, pytest.fail)
    chunks = []
    assert client.chat_stream(_input("short"), 100, chunks.append) == "short"
    assert chunks == ["short"]


def test_preflight_retains_api_and_embedding_checks():
    config = LLMConfig(model="synthetic")
    config.embedding.mode = "api"
    config.embedding.base_url = "https://example.invalid"

    def issues():
        return preflight_ai_run("translate", config, [object()], dependency_available=lambda _: True)

    assert issues().blocking_issues[0].code == AiPreflightCode.MISSING_API_KEY
    config.provider = "codex"
    assert not issues().blocking_issues
    assert issues().optional_issues[0].code == AiPreflightCode.MISSING_EMBEDDING_CONFIGURATION
    config.model = ""
    assert not issues().blocking_issues
    config.provider, config.api_key = "anthropic", "fixture"
    assert issues().blocking_issues[0].code == AiPreflightCode.MISSING_MODEL
