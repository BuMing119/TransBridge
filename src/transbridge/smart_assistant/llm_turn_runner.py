# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Run one native or text turn without a worker, UI or shared conversation state."""

from collections.abc import Callable
from dataclasses import replace

from transbridge.infra.llm_tool_calling import LlmToolProtocolError, LlmTurn, require_complete_tool_call
from transbridge.infra.llm_usage import LlmUsage, UsageAttempt, supports_send_permit, usage_options


class TurnCancelled(Exception):
    """The owner stopped this turn."""


def run_turn(
    client,
    messages: list[dict],
    *,
    max_tokens: int | None,
    tools=None,
    purpose="execution",
    cancelled: Callable[[], bool],
    on_chunk=None,
    on_usage=None,
    send_permit=None,
) -> str | LlmTurn:
    if cancelled():
        raise TurnCancelled
    model = getattr(client, "model", getattr(client, "_model", "unknown"))
    fallback = UsageAttempt("unknown", model, purpose)
    received: set[str] = set()
    chunks = []

    def usage_cb(usage: LlmUsage):
        if usage.attempt_id in received:
            return
        received.add(usage.attempt_id)
        if on_usage:
            on_usage(replace(usage, outcome="cancelled") if cancelled() else usage)

    def chunk_cb(chunk: str):
        if cancelled():
            raise TurnCancelled
        if tools is None:
            chunks.append(chunk)
        if on_chunk:
            on_chunk(chunk)

    outcome = "error"
    try:
        if tools is None:
            if send_permit is not None:
                raise LlmToolProtocolError("Delegation requires native tools")
            result = client.chat_stream(messages, max_tokens, chunk_cb)
            if result is None:
                result = "".join(chunks)
        else:
            method = client.chat_stream_with_tools
            kwargs = usage_options(method, usage_callback=usage_cb, purpose=purpose)
            if send_permit is not None:
                if not supports_send_permit(method) or type(max_tokens) is not int or max_tokens <= 0:
                    raise LlmToolProtocolError("Delegation requires per-attempt admission and a positive output limit")
                kwargs["send_permit"] = send_permit
            result = method(messages, max_tokens, tools, chunk_cb, **kwargs)
            if not isinstance(result, LlmTurn):
                raise LlmToolProtocolError("Missing native response")
            if result.usage is not None:
                usage_cb(result.usage)
            if result.stop_reason in {"length", "max_tokens", "error", "cancelled", "content_filter"}:
                raise LlmToolProtocolError("Incomplete native response")
            for call in result.tool_calls:
                require_complete_tool_call(call_id=call.id, tool_name=call.name, stop_reason=result.stop_reason)
        if cancelled():
            raise TurnCancelled
        outcome = "completed"
        return result
    finally:
        # Legacy foreground clients may not supply usage. A refused delegation has no wire attempt.
        if not received and send_permit is None:
            usage_cb(fallback.finish(outcome="cancelled" if cancelled() else outcome))
