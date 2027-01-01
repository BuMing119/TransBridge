# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""OpenAI Chat Completions adapter for provider-neutral native tool calls."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
from typing import Any

from transbridge.application.security.diagnostic_logging import credential_diagnostics
from transbridge.infra.llm_call_log import log_provider, observe_text, observe_tool, send_request
from transbridge.infra.llm_tool_calling import (
    LlmToolCall,
    LlmToolDefinition,
    LlmToolProtocolError,
    LlmTurn,
    parse_tool_arguments,
    require_complete_tool_call,
    run_tool_attempts,
)
from transbridge.infra.llm_usage import SendPermit, UsageAttempt, single_attempt_client
from transbridge.infra.prompt_cache import (
    extract_prompt_cache_directives,
    is_cache_parameter_rejection,
    prepare_openai_chat_cache_request,
)


@dataclass
class _PendingToolCall:
    call_id: str = ""
    name: str = ""
    arguments: str = ""


@dataclass
class _StreamAccumulator:
    text: str = ""
    stop_reason: str | None = None
    saw_event: bool = False

    def __post_init__(self) -> None:
        self.tool_calls: dict[int, _PendingToolCall] = {}


def _field(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def _openai_tools(tools: list[LlmToolDefinition]) -> list[dict[str, Any]]:
    converted = []
    for tool in tools:
        function = {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.input_schema,
        }
        if tool.strict:
            function["strict"] = True
        converted.append({
            "type": "function",
            "function": function,
        })
    return converted


def _request_kwargs(
    owner: Any,
    messages: list[dict],
    max_tokens: int,
    tools: list[LlmToolDefinition],
) -> dict[str, Any]:
    request = prepare_openai_chat_cache_request(
        model=owner._model,
        base_url=owner._base_url,
        messages=_convert_messages(messages),
    )
    kwargs: dict[str, Any] = {
        "model": owner._model,
        "messages": request["messages"],
        "stream": True,
        "stream_options": {"include_usage": True},
        "tools": _openai_tools(tools),
        "tool_choice": "auto",
    }
    if request["request_options"]:
        kwargs["extra_body"] = dict(request["request_options"])
    if max_tokens > 0:
        kwargs["max_tokens"] = max_tokens
    if not tools:
        kwargs.pop("tools")
        kwargs.pop("tool_choice")
    return kwargs


def _convert_messages(messages: list[dict]) -> list[dict[str, Any]]:
    """Map canonical tool history to OpenAI Chat Completions messages."""
    converted: list[dict[str, Any]] = []
    for message in messages:
        role = message.get("role")
        if role == "tool":
            converted.append({
                "role": "tool",
                "tool_call_id": str(message.get("tool_call_id", "")),
                "content": str(message.get("content", "")),
            })
            continue

        item = {
            key: deepcopy(value)
            for key, value in message.items()
            if key not in {"tool_calls", "provider_content", "display_summary", "is_error", "name"}
        }
        if role == "assistant" and message.get("tool_calls"):
            item["tool_calls"] = []
            for raw_call in message["tool_calls"]:
                call = raw_call if isinstance(raw_call, LlmToolCall) else LlmToolCall.from_dict(raw_call)
                item["tool_calls"].append({
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments, ensure_ascii=False),
                    },
                })
        converted.append(item)
    return converted


def _merge_tool_delta(accumulator: _StreamAccumulator, delta: Any) -> None:
    index = _field(delta, "index")
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise LlmToolProtocolError("The model returned a tool-call delta without a valid index")

    pending = accumulator.tool_calls.setdefault(index, _PendingToolCall())
    call_id = _field(delta, "id") or ""
    if call_id:
        if pending.call_id and pending.call_id != call_id:
            raise LlmToolProtocolError(f"Tool-call index {index} changed id during streaming")
        pending.call_id = call_id

    function = _field(delta, "function")
    if function is None:
        return
    name = _field(function, "name") or ""
    if name:
        if pending.name and pending.name != name:
            raise LlmToolProtocolError(f"Tool-call index {index} changed name during streaming")
        pending.name = name
    arguments = _field(function, "arguments") or ""
    if not isinstance(arguments, str):
        raise LlmToolProtocolError(f"Tool-call index {index} returned non-text argument data")
    pending.arguments += arguments


def _consume_stream(stream: Any, chunk_callback, accumulator: _StreamAccumulator, attempt: UsageAttempt) -> None:
    for chunk in stream:
        accumulator.saw_event = True
        choices = _field(chunk, "choices", ()) or ()
        attempt.observe(
            _field(chunk, "usage"),
            final=not choices or any(_field(choice, "finish_reason") is not None for choice in choices),
        )
        if not choices:
            continue
        choice = choices[0]
        stop_reason = _field(choice, "finish_reason")
        observe_text(_field(_field(choice, "delta"), "content") or "", stop_reason)
        if stop_reason is not None:
            accumulator.stop_reason = str(stop_reason)
        delta = _field(choice, "delta")
        if delta is None:
            continue

        text = _field(delta, "content") or ""
        if text:
            if not isinstance(text, str):
                raise LlmToolProtocolError("The model returned non-text content in a Chat Completions delta")
            accumulator.text += text
            chunk_callback(text)

        for tool_delta in _field(delta, "tool_calls", ()) or ():
            function = _field(tool_delta, "function")
            observe_tool(
                _field(tool_delta, "index"),
                _field(tool_delta, "id"),
                _field(function, "name"),
                _field(function, "arguments"),
            )
            _merge_tool_delta(accumulator, tool_delta)
    if accumulator.stop_reason is not None and attempt.raw:
        attempt.final_received = True


def _finalize(accumulator: _StreamAccumulator) -> LlmTurn:
    if accumulator.stop_reason is None:
        raise LlmToolProtocolError("The model stream ended without a finish_reason")
    if accumulator.tool_calls and accumulator.stop_reason != "tool_calls":
        if accumulator.stop_reason in {"length", "max_tokens"}:
            require_complete_tool_call(call_id="", tool_name="", stop_reason=accumulator.stop_reason)
        reason = accumulator.stop_reason or "<missing>"
        raise LlmToolProtocolError(f"The model returned tool calls with unexpected finish_reason: {reason}")
    if not accumulator.tool_calls and accumulator.stop_reason == "tool_calls":
        raise LlmToolProtocolError("The model returned finish_reason=tool_calls without any tool calls")
    if accumulator.stop_reason in {"length", "max_tokens", "content_filter"}:
        raise LlmToolProtocolError(f"The model response was incomplete: {accumulator.stop_reason}")

    calls: list[LlmToolCall] = []
    for index in sorted(accumulator.tool_calls):
        pending = accumulator.tool_calls[index]
        require_complete_tool_call(
            call_id=pending.call_id,
            tool_name=pending.name,
            stop_reason=accumulator.stop_reason,
        )
        calls.append(
            LlmToolCall(
                id=pending.call_id,
                name=pending.name,
                arguments=parse_tool_arguments(
                    pending.arguments,
                    call_id=pending.call_id,
                    tool_name=pending.name,
                ),
            )
        )
    return LlmTurn(
        text=accumulator.text,
        tool_calls=tuple(calls),
        stop_reason=accumulator.stop_reason,
    )


@credential_diagnostics
@log_provider("openai")
def chat_stream_with_tools(
    owner: Any,
    messages: list[dict],
    max_tokens: int,
    tools: list[LlmToolDefinition],
    chunk_callback,
    *,
    usage_callback=None,
    purpose: str = "execution",
    send_permit: SendPermit | None = None,
) -> LlmTurn:
    """Run one native OpenAI-compatible streaming tool-call turn.

    ``owner`` is an ``OpenAICompatibleClient``-shaped object. Keeping the SDK
    mechanics here lets the main client delegate without coupling the neutral
    tool-call contracts to OpenAI response models.
    """

    with owner._lock:
        client = single_attempt_client(owner._client)
        owner._active_requests += 1
    try:
        kwargs = _request_kwargs(owner, messages, max_tokens, tools)
        cache_fields = tuple(kwargs.get("extra_body", ()))
        has_explicit_breakpoints = "prompt_cache_options" in cache_fields
        if has_explicit_breakpoints:
            cache_fields += ("prompt_cache_breakpoint",)

        accumulator = _StreamAccumulator()

        def send(attempt: UsageAttempt) -> LlmTurn:
            with send_request(client.chat.completions.create, kwargs, attempt) as stream:
                _consume_stream(stream, chunk_callback, accumulator, attempt)
            return _finalize(accumulator)

        def prepare_retry(exc: Exception) -> str | None:
            if accumulator.saw_event:
                return None
            usage_rejected = is_cache_parameter_rejection(exc, fields=("stream_options", "include_usage"))
            cache_rejected = is_cache_parameter_rejection(exc, fields=cache_fields)
            if cache_rejected:
                kwargs.pop("extra_body")
                if has_explicit_breakpoints:
                    kwargs["messages"], _ = extract_prompt_cache_directives(_convert_messages(messages))
            if usage_rejected:
                kwargs.pop("stream_options", None)
                return "usage_parameter_unsupported"
            return "cache_parameter_unsupported" if cache_rejected else None

        return run_tool_attempts(
            provider="openai",
            model=owner._model,
            purpose=purpose,
            usage_callback=usage_callback,
            send_permit=send_permit,
            send=send,
            prepare_retry=prepare_retry,
        )
    finally:
        with owner._lock:
            owner._active_requests -= 1


__all__ = ["chat_stream_with_tools"]
