from __future__ import annotations

from contextlib import contextmanager
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from transbridge.application.local_logs import bind_group, read_requests, shutdown_logs, start_group
from transbridge.infra.assistant_prompt_cache import decorate_assistant_messages
from transbridge.infra.llm_tool_calling import (
    LlmToolDefinition,
    LlmToolProtocolError,
)
from transbridge.infra.openai_tool_calling import chat_stream_with_tools


class _Lock:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class _Stream:
    def __init__(self, events=(), *, enter_error: Exception | None = None):
        self._events = tuple(events)
        self._enter_error = enter_error

    def __enter__(self):
        if self._enter_error is not None:
            raise self._enter_error
        return self

    def __exit__(self, *_args):
        return False

    def __iter__(self):
        return iter(self._events)


class _FailingStream(_Stream):
    def __init__(self, events, error: Exception):
        super().__init__(events)
        self._error = error

    def __iter__(self):
        yield from self._events
        raise self._error


class _CacheRejected(RuntimeError):
    status_code = 400


def _owner(*streams: _Stream, model="gpt-test", base_url="https://api.openai.com/v1"):
    create = MagicMock(side_effect=streams)
    return SimpleNamespace(
        _model=model,
        _base_url=base_url,
        _lock=_Lock(),
        _client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))),
        _active_requests=0,
    )


def _choice(*, content=None, tool_calls=None, finish_reason=None):
    delta = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=finish_reason)])


def _tool_delta(index: int, *, call_id=None, name=None, arguments=None):
    return SimpleNamespace(
        index=index,
        id=call_id,
        type="function" if call_id else None,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def _tools() -> list[LlmToolDefinition]:
    return [
        LlmToolDefinition(
            name="alpha",
            description="Alpha tool",
            input_schema={
                "type": "object",
                "properties": {"x": {"type": "integer"}},
                "required": ["x"],
                "additionalProperties": False,
            },
            strict=True,
        ),
        LlmToolDefinition(
            name="beta",
            description="Beta tool",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        ),
    ]


def test_streams_text_and_aggregates_interleaved_tool_calls_by_index() -> None:
    owner = _owner(
        _Stream([
            _choice(content="Checking "),
            _choice(tool_calls=[_tool_delta(1, call_id="call-b", name="beta", arguments='{"y":')]),
            _choice(tool_calls=[_tool_delta(0, call_id="call-a", name="alpha", arguments='{"x":')]),
            _choice(tool_calls=[_tool_delta(1, arguments="2}")]),
            _choice(tool_calls=[_tool_delta(0, arguments="1}")]),
            _choice(content="done", finish_reason="tool_calls"),
        ])
    )
    chunks: list[str] = []

    turn = chat_stream_with_tools(owner, [{"role": "user", "content": "run"}], 128, _tools(), chunks.append)

    assert turn.text == "Checking done"
    assert chunks == ["Checking ", "done"]
    assert [(call.id, call.name, call.arguments) for call in turn.tool_calls] == [
        ("call-a", "alpha", {"x": 1}),
        ("call-b", "beta", {"y": 2}),
    ]
    assert turn.stop_reason == "tool_calls"
    assert owner._active_requests == 0

    kwargs = owner._client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == "gpt-test"
    assert kwargs["stream"] is True
    assert kwargs["tool_choice"] == "auto"
    assert kwargs["max_tokens"] == 128
    assert kwargs["tools"][0] == {
        "type": "function",
        "function": {
            "name": "alpha",
            "description": "Alpha tool",
            "parameters": _tools()[0].input_schema,
            "strict": True,
        },
    }
    assert "strict" not in kwargs["tools"][1]["function"]


def test_plain_text_turn_accepts_stop_finish_reason() -> None:
    owner = _owner(_Stream([_choice(content="hello"), _choice(finish_reason="stop")]))

    turn = chat_stream_with_tools(owner, [{"role": "user", "content": "hi"}], 0, _tools(), lambda _text: None)

    assert turn.text == "hello"
    assert turn.tool_calls == ()
    assert turn.stop_reason == "stop"
    assert "max_tokens" not in owner._client.chat.completions.create.call_args.kwargs


def test_converts_canonical_assistant_calls_and_tool_results() -> None:
    owner = _owner(_Stream([_choice(content="done"), _choice(finish_reason="stop")]))
    messages = [
        {"role": "user", "content": "run"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "call-old", "name": "alpha", "arguments": {"x": 1}}],
            "provider_content": [{"type": "tool_use", "id": "ignored"}],
        },
        {
            "role": "tool",
            "tool_call_id": "call-old",
            "name": "alpha",
            "content": '{"success": true}',
            "display_summary": "ok",
            "is_error": False,
        },
    ]

    chat_stream_with_tools(owner, messages, 64, _tools(), lambda _text: None)

    sent = owner._client.chat.completions.create.call_args.kwargs["messages"]
    assert sent[1] == {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": "call-old",
                "type": "function",
                "function": {"name": "alpha", "arguments": '{"x": 1}'},
            }
        ],
    }
    assert sent[2] == {"role": "tool", "tool_call_id": "call-old", "content": '{"success": true}'}


@pytest.mark.parametrize(
    ("delta", "finish_reason", "message"),
    [
        (_tool_delta(0, name="alpha", arguments="{}"), "tool_calls", "without an id or name"),
        (_tool_delta(0, call_id="call-a", arguments="{}"), "tool_calls", "without an id or name"),
        (_tool_delta(0, call_id="call-a", name="alpha", arguments="{"), "tool_calls", "invalid JSON"),
        (_tool_delta(0, call_id="call-a", name="alpha", arguments="{}"), "stop", "finish_reason"),
        (_tool_delta(0, call_id="call-a", name="alpha", arguments="{}"), "length", "before the tool call"),
    ],
)
def test_rejects_incomplete_or_malformed_tool_calls(delta, finish_reason, message) -> None:
    owner = _owner(_Stream([_choice(tool_calls=[delta]), _choice(finish_reason=finish_reason)]))

    with pytest.raises(LlmToolProtocolError, match=message):
        chat_stream_with_tools(owner, [{"role": "user", "content": "run"}], 64, _tools(), lambda _text: None)

    assert owner._active_requests == 0


def _assistant_messages():
    return decorate_assistant_messages(
        [{"role": "system", "content": "stable rules"}, {"role": "user", "content": "run"}],
        namespace="session",
    )


def test_cache_rejection_before_events_retries_clean_and_preserves_tools() -> None:
    error = _CacheRejected("prompt_cache_key unsupported")
    owner = _owner(
        _Stream(enter_error=error),
        _Stream([_choice(content="ok"), _choice(finish_reason="stop")]),
        model="gpt-4.1",
    )
    records = []
    turn = chat_stream_with_tools(
        owner, _assistant_messages(), 32, _tools(), lambda _text: None, usage_callback=records.append
    )

    assert turn.text == "ok"
    assert owner._client.chat.completions.create.call_count == 2
    first, second = [call.kwargs for call in owner._client.chat.completions.create.call_args_list]
    assert first["extra_body"]["prompt_cache_key"].startswith("assistant.")
    assert second == {key: value for key, value in first.items() if key != "extra_body"}
    assert records[0].degradation == "cache_parameter_unsupported"


def test_local_log_replays_each_sdk_attempt_and_preserves_interrupted_tool_json(tmp_path):
    group = start_group("translation", "tools", root=tmp_path)
    owner = _owner(
        _Stream(enter_error=_CacheRejected("prompt_cache_key unsupported")),
        _FailingStream(
            [
                _choice(content="password: swordfish "),
                _choice(content="opaque-"),
                _choice(content="value"),
                _choice(tool_calls=[_tool_delta(0, call_id="abc", name="alpha", arguments='{"x":')]),
            ],
            RuntimeError("offline"),
        ),
        model="gpt-4.1",
    )
    owner._api_key = "opaque-value"
    records = []
    with bind_group(group, task="child"), pytest.raises(RuntimeError, match="offline"):
        chat_stream_with_tools(
            owner, _assistant_messages(), 32, _tools(), lambda _: None, usage_callback=records.append
        )
    group.close("failed")
    shutdown_logs()
    sent = owner._client.chat.completions.create.call_args_list
    assert list(read_requests(group.directory)) == [
        (usage.attempt_id, request.kwargs) for usage, request in zip(records, sent, strict=True)
    ]
    log = (group.directory / "events.jsonl").read_text(encoding="utf-8")
    assert "opaque-" not in log and "password: swordfish" in log
    assert log.count("Alpha tool") == 1
    events = [json.loads(row) for row in log.splitlines()]
    responses = [row for row in events if row["kind"] == "response"]
    assert responses[-1]["status"] == "interrupted"
    assert responses[-1]["tool_calls"][0]["arguments"] == '{"x":'
    assert responses[-1]["task"] == "child"


@pytest.mark.parametrize(
    ("base_url", "message", "sends_cache_options"),
    [
        ("https://proxy.invalid/v1", "prompt_cache_key unsupported", False),
        ("https://api.openai.com/v1", "Invalid cached account state", True),
        ("https://api.openai.com/v1", "Unknown parameter prompt_cache_options", True),
    ],
)
def test_only_rejection_of_a_sent_cache_parameter_triggers_retry(base_url, message, sends_cache_options) -> None:
    error = _CacheRejected(message)
    owner = _owner(_Stream(enter_error=error), model="gpt-4.1", base_url=base_url)

    with pytest.raises(_CacheRejected) as caught:
        chat_stream_with_tools(owner, _assistant_messages(), 32, _tools(), lambda _text: None)

    assert caught.value is error
    create = owner._client.chat.completions.create
    assert ("extra_body" in create.call_args.kwargs) is sends_cache_options
    assert create.call_count == 1


def test_cache_rejection_after_any_stream_event_is_not_retried() -> None:
    error = _CacheRejected("prompt_cache_key rejected")
    owner = _owner(_FailingStream([_choice(content="partial")], error), model="gpt-4.1")
    chunks: list[str] = []

    with pytest.raises(_CacheRejected):
        chat_stream_with_tools(owner, _assistant_messages(), 32, _tools(), chunks.append)

    assert chunks == ["partial"]
    assert owner._client.chat.completions.create.call_count == 1
    assert owner._active_requests == 0


def test_non_cache_request_error_is_not_retried() -> None:
    owner = _owner(_Stream(enter_error=RuntimeError("network unavailable")))

    with pytest.raises(RuntimeError, match="network unavailable"):
        chat_stream_with_tools(owner, [{"role": "user", "content": "run"}], 32, _tools(), lambda _text: None)

    assert owner._client.chat.completions.create.call_count == 1
    assert owner._active_requests == 0


def test_usage_mentioned_in_an_unrelated_network_failure_is_not_retried():
    owner = _owner(_Stream(enter_error=_CacheRejected("connection dropped while reading stream_options")))
    with pytest.raises(_CacheRejected, match="connection dropped"):
        chat_stream_with_tools(owner, [], 32, [], lambda _: None)
    assert owner._client.chat.completions.create.call_count == 1


def test_rejects_duplicate_tool_call_ids() -> None:
    owner = _owner(
        _Stream([
            _choice(tool_calls=[_tool_delta(0, call_id="dup", name="alpha", arguments="{}")]),
            _choice(tool_calls=[_tool_delta(1, call_id="dup", name="beta", arguments="{}")]),
            _choice(finish_reason="tool_calls"),
        ])
    )

    with pytest.raises(LlmToolProtocolError, match="duplicate"):
        chat_stream_with_tools(owner, [{"role": "user", "content": "run"}], 64, _tools(), lambda _text: None)


@pytest.mark.parametrize("finish_reason", [None, "tool_calls", "length"])
def test_rejects_incomplete_text_only_streams(finish_reason) -> None:
    events = [_choice(content="partial")]
    if finish_reason is not None:
        events.append(_choice(finish_reason=finish_reason))
    owner = _owner(_Stream(events))

    with pytest.raises(LlmToolProtocolError):
        chat_stream_with_tools(owner, [{"role": "user", "content": "run"}], 64, _tools(), lambda _text: None)


def test_usage_only_terminal_chunk_and_empty_tools():
    owner = _owner(
        _Stream([
            _choice(content="hello", finish_reason="stop"),
            {
                "choices": [],
                "usage": {"prompt_tokens": 100, "completion_tokens": 4, "prompt_tokens_details": {"cached_tokens": 80}},
            },
        ])
    )
    records = []
    turn = chat_stream_with_tools(owner, [], 64, [], lambda _: None, usage_callback=records.append, purpose="summary")
    assert turn.usage is records[0]
    assert turn.usage.input_tokens == 100
    assert turn.usage.cache_read_tokens == 80
    assert turn.usage.purpose == "summary"
    kwargs = owner._client.chat.completions.create.call_args.kwargs
    assert kwargs["stream_options"] == {"include_usage": True}
    assert "tools" not in kwargs and "tool_choice" not in kwargs


def test_usage_rejection_has_two_distinct_attempts_and_only_one_fallback():
    owner = _owner(
        _Stream(enter_error=_CacheRejected("stream_options unsupported")),
        _Stream([_choice(content="ok", finish_reason="stop")]),
    )
    records, events = [], []

    @contextmanager
    def permit(attempt):
        events.append(("enter", attempt.attempt_id))
        try:
            yield
        finally:
            events.append(("exit", attempt.attempt_id))

    chat_stream_with_tools(owner, [], 64, [], lambda _: None, usage_callback=records.append, send_permit=permit)
    assert len(records) == 2
    assert events == [(action, record.attempt_id) for record in records for action in ("enter", "exit")]
    assert [call.kwargs["max_tokens"] for call in owner._client.chat.completions.create.call_args_list] == [64, 64]
    assert records[0].degradation == "usage_parameter_unsupported"
    assert records[1].retry_of == records[0].attempt_id
    assert records[1].attempt_id != records[0].attempt_id
    assert records[0].input_tokens is None
    assert "stream_options" not in owner._client.chat.completions.create.call_args.kwargs


def test_rejected_permit_is_not_a_provider_error_and_has_no_usage():
    owner = _owner()
    attempts, records = [], []

    def deny(attempt):
        attempts.append(attempt)
        raise _CacheRejected("stream_options unsupported")

    with pytest.raises(_CacheRejected):
        chat_stream_with_tools(owner, [], 32, [], lambda _: None, usage_callback=records.append, send_permit=deny)
    assert len(attempts) == 1
    assert records == []
    assert owner._active_requests == owner._client.chat.completions.create.call_count == 0


def test_usage_rejection_after_event_is_not_retried():
    owner = _owner(_FailingStream([_choice(content="partial")], _CacheRejected("include_usage unsupported")))
    records = []
    with pytest.raises(_CacheRejected):
        chat_stream_with_tools(owner, [], 64, [], lambda _: None, usage_callback=records.append)
    assert len(records) == 1
    assert records[0].completeness == "unknown"
    assert owner._client.chat.completions.create.call_count == 1


def test_base_exception_cancellation_emits_unknown_usage():
    class Cancelled(BaseException):
        pass

    def cancel(_):
        raise Cancelled()

    owner = _owner(_Stream([_choice(content="partial")]))
    records = []
    with pytest.raises(Cancelled):
        chat_stream_with_tools(owner, [], 64, [], cancel, usage_callback=records.append)
    assert records[0].outcome == "cancelled"
    assert records[0].input_tokens is None
    assert owner._active_requests == 0


def test_usage_received_before_protocol_failure_is_retained():
    owner = _owner(
        _Stream([
            {"choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": 8}},
            _choice(finish_reason="length"),
        ])
    )
    records = []
    with pytest.raises(LlmToolProtocolError):
        chat_stream_with_tools(owner, [], 64, [], lambda _: None, usage_callback=records.append)
    assert records[0].input_tokens == 50
    assert records[0].outcome == "error"


def test_nonterminal_usage_followed_by_timeout_is_partial():
    chunk = _choice(content="partial")
    chunk.usage = {"prompt_tokens": 50, "completion_tokens": 3}
    owner = _owner(_FailingStream([chunk], TimeoutError("stream timed out")))
    records = []
    with pytest.raises(TimeoutError):
        chat_stream_with_tools(owner, [], 64, [], lambda _: None, usage_callback=records.append)
    assert records[0].input_tokens == 50
    assert records[0].completeness == "partial"


def test_ten_rounds_replay_only_retained_messages_and_tool_versions(tmp_path):
    group = start_group("assistant", "助手", owner="owner", session_id="session", root=tmp_path)
    owner = _owner(*[_Stream([_choice(content=f"ok-{i}", finish_reason="stop")]) for i in range(10)])
    tools = _tools()
    expected = []
    with bind_group(group, actor="main"):
        for index in range(10):
            if index == 6:
                tools[0] = LlmToolDefinition("alpha", "Changed definition", {"type": "object"})
            history = [
                {"role": "system", "content": "immutable system"},
                {"role": "user", "content": f"临时提示词 {index}\n术语 token=quest"},
            ]
            if index > 4:
                history.insert(1, {"role": "user", "content": "compressed context"})
            turn = chat_stream_with_tools(owner, history, 128, tools, lambda _: None)
            expected.append((turn.usage.attempt_id, owner._client.chat.completions.create.call_args.kwargs))
    group.close("completed")
    shutdown_logs()
    tools.clear()
    owner._model = "new-model"
    assert list(read_requests(group.directory)) == expected
    log = (group.directory / "events.jsonl").read_text(encoding="utf-8")
    for unchanged in ("immutable system", "compressed context", "Alpha tool", "Changed definition", "Beta tool"):
        assert log.count(unchanged) == 1
