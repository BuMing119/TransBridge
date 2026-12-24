# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Provider-neutral contracts for native LLM tool calling."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
import json
import logging
import time
from typing import Any

from transbridge.infra.llm_usage import LlmUsage, SendPermit, UsageAttempt, UsageCallback

logger = logging.getLogger(__name__)


class LlmToolProtocolError(ValueError):
    """A Provider returned an incomplete or malformed tool call."""


@dataclass(frozen=True)
class LlmToolDefinition:
    """A function tool definition independent from a Provider SDK."""

    name: str
    description: str
    input_schema: dict[str, Any]
    strict: bool = False


@dataclass(frozen=True)
class LlmToolCall:
    """One complete tool call emitted by a model."""

    id: str
    name: str
    arguments: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "arguments": self.arguments}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LlmToolCall:
        arguments = data.get("arguments", {})
        if not isinstance(arguments, dict):
            raise LlmToolProtocolError("Tool call arguments must be a JSON object")
        return cls(id=str(data.get("id", "")), name=str(data.get("name", "")), arguments=arguments)


@dataclass(frozen=True)
class LlmTurn:
    """One complete assistant turn, including native tool calls when present."""

    text: str = ""
    tool_calls: tuple[LlmToolCall, ...] = ()
    stop_reason: str | None = None
    provider_content: tuple[dict[str, Any], ...] = field(default_factory=tuple, repr=False)
    usage: LlmUsage | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        call_ids = [call.id for call in self.tool_calls]
        if len(call_ids) != len(set(call_ids)):
            raise LlmToolProtocolError("The model returned duplicate tool call ids")

    def to_assistant_message(self) -> dict[str, Any]:
        message: dict[str, Any] = {"role": "assistant", "content": self.text}
        if self.tool_calls:
            message["tool_calls"] = [call.to_dict() for call in self.tool_calls]
        if self.provider_content:
            message["provider_content"] = [dict(block) for block in self.provider_content]
        return message


def run_tool_attempts(
    *,
    provider: str,
    model: str,
    purpose: str,
    usage_callback: UsageCallback | None,
    send_permit: SendPermit | None,
    send: Callable[[UsageAttempt], LlmTurn],
    prepare_retry: Callable[[Exception], str | None],
) -> LlmTurn:
    """Grant a fresh permit per send and settle after releasing its slot.

    Only errors raised by the provider operation are eligible for a single
    compatibility retry. A denied permit produces no wire usage record.
    """
    retry_of = None
    while True:
        attempt = UsageAttempt(provider, model, purpose, usage_callback, retry_of=retry_of)
        attempt.send_started = False
        provider_error = None
        try:
            with send_permit(attempt) if send_permit is not None else nullcontext():
                attempt.send_started = True
                attempt.started = time.monotonic()
                try:
                    turn = send(attempt)
                except BaseException as exc:
                    provider_error = exc
                    raise
            if provider_error is not None:
                # A suppressing permit must not turn a failed send into a success.
                raise provider_error
        except BaseException as exc:
            if not attempt.send_started:
                raise
            reason = None
            try:
                if retry_of is None and exc is provider_error and isinstance(exc, Exception):
                    reason = prepare_retry(exc)
            finally:
                attempt.finish(outcome="error" if isinstance(exc, Exception) else "cancelled", degradation=reason)
            if not reason:
                raise
            logger.warning("%s optional parameters rejected, retrying once: %s", provider, reason)
            retry_of = attempt.attempt_id
        else:
            return replace(turn, usage=attempt.finish())


def parse_tool_arguments(raw: str, *, call_id: str, tool_name: str) -> dict[str, Any]:
    """Parse a complete Provider argument string and reject partial/non-object JSON."""

    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        raise LlmToolProtocolError(
            f"Tool call {call_id or '<missing>'} ({tool_name or '<missing>'}) returned invalid JSON arguments"
        ) from exc
    if not isinstance(value, dict):
        raise LlmToolProtocolError(
            f"Tool call {call_id or '<missing>'} ({tool_name or '<missing>'}) arguments must be a JSON object"
        )
    return value


def require_complete_tool_call(*, call_id: str, tool_name: str, stop_reason: str | None) -> None:
    """Reject calls that cannot be safely associated or were cut off by the Provider."""

    if stop_reason in {"length", "max_tokens"}:
        raise LlmToolProtocolError("The model response ended before the tool call was complete")
    if not call_id or not tool_name:
        raise LlmToolProtocolError("The model returned a tool call without an id or name")
