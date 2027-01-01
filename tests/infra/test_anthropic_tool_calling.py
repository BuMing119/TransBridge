from __future__ import annotations

from contextlib import contextmanager
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from transbridge.infra import anthropic_tool_calling as adapter
from transbridge.infra.assistant_prompt_cache import decorate_assistant_messages
from transbridge.infra.llm_tool_calling import LlmToolDefinition, LlmToolProtocolError
from transbridge.infra.prompt_cache import attach_prompt_cache_directive


def test_usage_start_delta_and_final_snapshot_are_not_added():
    start = {"input_tokens": 10, "output_tokens": 1, "cache_read_input_tokens": 40, "cache_creation_input_tokens": 20}
    final = SimpleNamespace(
        stop_reason="end_turn", content=[_block("text", text="ok")], usage={**start, "output_tokens": 9}
    )
    owner = _owner([
        _Stream(
            [
                _block("message_start", message={"usage": start}),
                _block("message_delta", usage={"output_tokens": 4}),
                _block("message_delta", usage={"output_tokens": 9}),
                _block("message_stop"),
            ],
            final,
        )
    ])
    records = []
    turn = adapter.chat_stream_with_tools(
        owner, [], 128, [], lambda _: None, usage_callback=records.append, purpose="summary"
    )
    assert turn.usage is records[0]
    assert (turn.usage.input_tokens, turn.usage.output_tokens) == (70, 9)
    assert turn.usage.completeness == "complete"
    assert "tools" not in owner._client.messages.stream.call_args.kwargs


def test_cancelled_anthropic_stream_preserves_partial_usage():
    class Cancelled(BaseException):
        pass

    class CancelledStream(_Stream):
        def __iter__(self):
            yield _block(
                "message_start",
                message={
                    "usage": {
                        "input_tokens": 10,
                        "output_tokens": 1,
                        "cache_read_input_tokens": 40,
                        "cache_creation_input_tokens": 0,
                    }
                },
            )
            yield _block("message_delta", usage={"output_tokens": 7})
            raise Cancelled()

    owner = _owner([CancelledStream([], None)])
    records = []
    with pytest.raises(Cancelled):
        adapter.chat_stream_with_tools(owner, [], 128, [], lambda _: None, usage_callback=records.append)
    assert len(records) == 1
    assert (records[0].input_tokens, records[0].output_tokens) == (50, 7)
    assert records[0].completeness == "partial"
    assert records[0].outcome == "cancelled"
    assert owner._active_requests == 0


@pytest.mark.parametrize("error", [RuntimeError, TypeError])
def test_network_error_mentioning_system_does_not_trigger_compatibility_retry(error):
    owner = _owner([error("system connection timed out")])
    records = []
    with pytest.raises(error):
        adapter.chat_stream_with_tools(
            owner, [{"role": "system", "content": "rules"}], 128, [], lambda _: None, usage_callback=records.append
        )
    assert owner._client.messages.stream.call_count == 1
    assert len(records) == 1
    assert records[0].input_tokens is None


class _Stream:
    def __init__(self, events, final_message):
        self._events = events
        self._final_message = final_message

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def __iter__(self):
        return iter(self._events)

    def get_final_message(self):
        return self._final_message


def _block(block_type: str, **values):
    return SimpleNamespace(type=block_type, **values)


def _owner(stream_side_effect, *, model="claude-sonnet-4-6"):
    messages_api = MagicMock()
    messages_api.stream.side_effect = stream_side_effect
    return SimpleNamespace(
        _lock=threading.Lock(),
        _client=SimpleNamespace(messages=messages_api, base_url="https://api.anthropic.com"),
        _active_requests=0,
        _model=model,
    )


def _tool(*, strict: bool = True):
    return LlmToolDefinition(
        name="lookup",
        description="Look up one entry",
        input_schema={
            "type": "object",
            "properties": {"key": {"type": "string"}},
            "required": ["key"],
            "additionalProperties": False,
        },
        strict=strict,
    )


def test_log_preserves_converted_parameters_and_excludes_thinking_and_write_only_fields(tmp_path):
    from transbridge.application.local_logs import bind_group, read_requests, shutdown_logs, start_group

    tool = _tool()
    tool.input_schema["properties"]["access"] = {"type": "string", "writeOnly": True}
    final = SimpleNamespace(
        stop_reason="tool_use",
        content=[
            _block("thinking", thinking="hidden-data", signature="hidden-signature"),
            _block("text", text="visible-words secret-canary"),
            _block("tool_use", id="tool_1", name="lookup", input={"key": "token=test", "access": "secret-canary"}),
        ],
    )
    owner = _owner([_Stream([], final)])
    group = start_group("translation", "tools", root=tmp_path)
    with bind_group(group):
        turn = adapter.chat_stream_with_tools(
            owner,
            [
                {"role": "system", "content": "stable rules"},
                {"role": "user", "content": "test"},
            ],
            64,
            [tool],
            lambda _: None,
        )
    group.close("completed")
    shutdown_logs()
    assert list(read_requests(group.directory)) == [
        (turn.usage.attempt_id, owner._client.messages.stream.call_args.kwargs)
    ]
    log = (group.directory / "events.jsonl").read_text(encoding="utf-8")
    assert "hidden-" not in log and "secret-canary" not in log
    assert log.count("visible-words") == 1 and "token=test" in log
    assert turn.tool_calls[0].arguments["access"] == "secret-canary"


def test_maps_history_tools_stream_events_and_complete_message():
    events = [
        _block("content_block_delta", delta=_block("text_delta", text="正在")),
        _block("content_block_delta", delta=_block("input_json_delta", partial_json='{"key":')),
        _block("content_block_delta", delta=_block("text_delta", text="查询")),
    ]
    final = SimpleNamespace(
        stop_reason="tool_use",
        content=[
            _block("thinking", thinking="summary", signature="signed"),
            _block("text", text="正在查询"),
            _block("tool_use", id="toolu_1", name="lookup", input={"key": "A"}),
        ],
    )
    owner = _owner([_Stream(events, final)])
    chunks: list[str] = []
    messages = [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "find A and B"},
        {
            "role": "assistant",
            "content": "calling",
            "tool_calls": [
                {"id": "old_1", "name": "lookup", "arguments": {"key": "A"}},
                {"id": "old_2", "name": "lookup", "arguments": {"key": "B"}},
            ],
        },
        {"role": "tool", "tool_call_id": "old_1", "content": "result A"},
        {"role": "tool", "tool_call_id": "old_2", "content": "failed", "is_error": True},
        {"role": "user", "content": "continue"},
    ]

    turn = adapter.chat_stream_with_tools(owner, messages, 512, [_tool()], chunks.append)

    assert chunks == ["正在", "查询"]
    assert turn.text == "正在查询"
    assert turn.stop_reason == "tool_use"
    assert turn.tool_calls[0].id == "toolu_1"
    assert turn.tool_calls[0].arguments == {"key": "A"}
    assert [block["type"] for block in turn.provider_content] == ["thinking", "text", "tool_use"]
    assert turn.provider_content[0]["signature"] == "signed"
    assert owner._active_requests == 0

    kwargs = owner._client.messages.stream.call_args.kwargs
    assert kwargs["system"] == [{"type": "text", "text": "system"}]
    assert kwargs["tools"] == [
        {
            "name": "lookup",
            "description": "Look up one entry",
            "input_schema": _tool().input_schema,
            "strict": True,
        }
    ]
    assistant = kwargs["messages"][1]
    assert [block["type"] for block in assistant["content"]] == ["text", "tool_use", "tool_use"]
    result_message = kwargs["messages"][2]
    assert [block["type"] for block in result_message["content"]] == ["tool_result", "tool_result", "text"]
    assert result_message["content"][1]["is_error"] is True


def test_replays_provider_content_without_duplicating_text_or_tool_calls():
    provider_content = [
        {"type": "thinking", "thinking": "summary", "signature": "sig"},
        {"type": "tool_use", "id": "toolu_7", "name": "lookup", "input": {"key": "x"}},
    ]
    final = SimpleNamespace(stop_reason="end_turn", content=[_block("text", text="done")])
    owner = _owner([_Stream([], final)])

    adapter.chat_stream_with_tools(
        owner,
        [
            {"role": "user", "content": "go"},
            {
                "role": "assistant",
                "content": "must not duplicate",
                "tool_calls": [{"id": "toolu_7", "name": "lookup", "arguments": {"key": "x"}}],
                "provider_content": provider_content,
            },
            {"role": "tool", "tool_call_id": "toolu_7", "content": "ok"},
        ],
        256,
        [_tool(strict=False)],
        lambda _text: None,
    )

    kwargs = owner._client.messages.stream.call_args.kwargs
    assert kwargs["messages"][1]["content"] == provider_content
    assert "strict" not in kwargs["tools"][0]


def test_rejects_tool_call_cut_off_by_max_tokens():
    final = SimpleNamespace(
        stop_reason="max_tokens",
        content=[_block("tool_use", id="toolu_cut", name="lookup", input={"key": "A"})],
    )
    owner = _owner([_Stream([], final)])

    with pytest.raises(LlmToolProtocolError, match="before the tool call was complete"):
        adapter.chat_stream_with_tools(
            owner,
            [{"role": "user", "content": "lookup"}],
            16,
            [_tool()],
            lambda _text: None,
        )
    assert owner._active_requests == 0


def test_rejects_tool_use_with_unexpected_stop_reason():
    final = SimpleNamespace(
        stop_reason="end_turn",
        content=[_block("tool_use", id="toolu_bad", name="lookup", input={"key": "A"})],
    )
    owner = _owner([_Stream([], final)])

    with pytest.raises(LlmToolProtocolError, match="unexpected stop_reason"):
        adapter.chat_stream_with_tools(
            owner,
            [{"role": "user", "content": "lookup"}],
            16,
            [_tool()],
            lambda _text: None,
        )


def test_old_sdk_system_blocks_fall_back_to_text(monkeypatch):
    monkeypatch.setattr(
        adapter,
        "build_anthropic_system_blocks",
        lambda *_args, **_kwargs: (
            [{"type": "text", "text": "stable"}],
            [{"role": "user", "content": "hello"}],
        ),
    )
    final = SimpleNamespace(stop_reason="end_turn", content=[_block("text", text="ok")])
    owner = _owner([TypeError("system must be a string"), _Stream([], final)])

    turn = adapter.chat_stream_with_tools(
        owner,
        [{"role": "system", "content": "stable"}, {"role": "user", "content": "hello"}],
        128,
        [_tool(strict=False)],
        lambda _text: None,
    )

    assert turn.text == "ok"
    first, second = owner._client.messages.stream.call_args_list
    assert isinstance(first.kwargs["system"], list)
    assert second.kwargs["system"] == "stable"


class CacheRejected(RuntimeError):
    status_code = 400


def test_cache_rejection_retry_preserves_tools_and_uses_no_cache_messages():
    final = SimpleNamespace(stop_reason="end_turn", content=[_block("text", text="ok")])
    owner = _owner([CacheRejected("cache_control is unsupported"), _Stream([], final)], model="future-model")
    stable = attach_prompt_cache_directive(
        {"role": "system", "content": "stable"},
        cache_key="stable",
        profile="single_stable_prefix",
        breakpoint="FINAL",
    )

    attempts, records = [], []

    @contextmanager
    def permit(attempt):
        assert len(attempts) == len(records)
        attempts.append(attempt)
        yield

    turn = adapter.chat_stream_with_tools(
        owner,
        [stable, {"role": "user", "content": "hello"}],
        128,
        [_tool()],
        lambda _text: None,
        usage_callback=records.append,
        send_permit=permit,
    )

    assert turn.text == "ok"
    assert [attempt.attempt_id for attempt in attempts] == [usage.attempt_id for usage in records]
    assert records[1].retry_of == records[0].attempt_id != records[1].attempt_id
    assert turn.usage is records[1]
    first, second = owner._client.messages.stream.call_args_list
    assert first.kwargs["max_tokens"] == second.kwargs["max_tokens"] == 128
    assert first.kwargs["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert second.kwargs == {**first.kwargs, "system": [{"type": "text", "text": "stable"}]}


def _assistant_messages():
    return decorate_assistant_messages(
        [{"role": "system", "content": "stable"}, {"role": "user", "content": "hello"}],
        namespace="session",
    )


def test_permit_denial_cannot_be_mistaken_for_old_sdk_validation():
    owner = _owner([])
    attempts, records = [], []

    def deny(attempt):
        attempts.append(attempt)
        raise TypeError("system must be a string")

    with pytest.raises(TypeError, match="system"):
        adapter.chat_stream_with_tools(
            owner, _assistant_messages(), 32, [], lambda _: None, usage_callback=records.append, send_permit=deny
        )
    assert len(attempts) == 1
    assert records == []
    assert owner._active_requests == owner._client.messages.stream.call_count == 0


def test_unrelated_error_about_cache_does_not_trigger_compatibility_retry():
    owner = _owner([CacheRejected("Invalid cached account state")], model="claude-sonnet-5-5")
    with pytest.raises(CacheRejected, match="account state"):
        adapter.chat_stream_with_tools(owner, _assistant_messages(), 128, [_tool()], lambda _: None)
    assert owner._client.messages.stream.call_args.kwargs["cache_control"] == {"type": "ephemeral"}
    assert owner._client.messages.stream.call_count == 1


def test_cache_rejection_after_text_is_not_retried():
    class PartialStream(_Stream):
        def __iter__(self):
            yield _block("content_block_delta", delta=_block("text_delta", text="partial"))
            raise CacheRejected("cache_control is unsupported after output")

    owner = _owner([PartialStream([], None)], model="claude-sonnet-5-5")
    chunks: list[str] = []

    with pytest.raises(CacheRejected, match="after output"):
        adapter.chat_stream_with_tools(
            owner,
            _assistant_messages(),
            128,
            [_tool()],
            chunks.append,
        )
    assert chunks == ["partial"]
    assert owner._client.messages.stream.call_count == 1


def test_tool_event_prevents_cache_retry():
    class PartialToolStream(_Stream):
        def __iter__(self):
            yield _block("content_block_delta", delta=_block("input_json_delta", partial_json="{"))
            raise CacheRejected("cache_control is unsupported after tool delta")

    owner = _owner([PartialToolStream([], None)], model="claude-sonnet-5-5")
    with pytest.raises(CacheRejected, match="after tool delta"):
        adapter.chat_stream_with_tools(
            owner,
            _assistant_messages(),
            128,
            [_tool()],
            lambda _text: None,
        )
    assert owner._client.messages.stream.call_count == 1


def test_rejects_duplicate_tool_call_ids():
    final = SimpleNamespace(
        stop_reason="tool_use",
        content=[
            _block("tool_use", id="dup", name="lookup", input={"key": "A"}),
            _block("tool_use", id="dup", name="lookup", input={"key": "B"}),
        ],
    )
    owner = _owner([_Stream([], final)])

    with pytest.raises(LlmToolProtocolError, match="duplicate"):
        adapter.chat_stream_with_tools(
            owner,
            [{"role": "user", "content": "lookup"}],
            128,
            [_tool()],
            lambda _text: None,
        )


@pytest.mark.parametrize("stop_reason", [None, "tool_use", "max_tokens"])
def test_rejects_incomplete_text_only_messages(stop_reason):
    final = SimpleNamespace(stop_reason=stop_reason, content=[_block("text", text="partial")])
    owner = _owner([_Stream([], final)])

    with pytest.raises(LlmToolProtocolError):
        adapter.chat_stream_with_tools(
            owner,
            [{"role": "user", "content": "hello"}],
            128,
            [_tool()],
            lambda _text: None,
        )
