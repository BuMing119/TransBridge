# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Observe SDK dispatches after all protocol conversion, including compatibility retries."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
from uuid import uuid4

from transbridge.application.local_logs import current_group
from transbridge.application.security import SecretRedactor
from transbridge.infra.llm_log_projection import protected_arguments, tool_schemas, visible_request
from transbridge.infra.llm_structured_outputs import LlmStructuredOutputError
from transbridge.infra.llm_tool_calling import LlmToolProtocolError
from transbridge.infra.llm_usage import UsageAttempt


@dataclass
class WorkflowChannel:
    """Let the desktop write the raw text once to the viewer's existing channel."""

    write: Callable[[str], None]
    attempts: list[str] = field(default_factory=list)


_channel: ContextVar[WorkflowChannel | None] = ContextVar("workflow_channel", default=None)
_active: ContextVar[_Call | None] = ContextVar("provider_log_call", default=None)


def current_workflow_channel() -> WorkflowChannel | None:
    return _channel.get()


@contextmanager
def workflow_channel(write: Callable[[str], None]):
    target = WorkflowChannel(write)
    token = _channel.set(target)
    try:
        yield target
    finally:
        _channel.reset(token)


class _Call:
    def __init__(self, provider: str):
        self.provider = provider
        self.call_id = ""
        self.schemas = {}
        self.chunks: list[str] = []
        self.tools: dict[int, dict] = {}
        self.stream_order: list[int | None] = []
        self.received = False
        self.stop_reason = None

    def begin(self, parameters: dict, attempt: UsageAttempt | None):
        channel = _channel.get()
        previous = self.call_id
        if previous:
            self.finish(error="compatibility_retry")
        self.call_id = attempt.attempt_id if attempt else uuid4().hex
        self.chunks.clear()
        self.tools.clear()
        self.stream_order.clear()
        self.received = False
        self.stop_reason = None
        self.schemas = tool_schemas(parameters)
        if channel is not None:
            previous = channel.attempts[-1] if channel.attempts else None
            channel.attempts.append(self.call_id)
            channel.write(f"[REQUEST TO LLM]\n[REQUEST ID] {self.call_id}\n")
        group = current_group()
        group.request(self.call_id, visible_request(parameters, self.schemas))
        group.event(
            "dispatch",
            provider=self.provider,
            call_id=self.call_id,
            retry_of=attempt.retry_of if attempt else previous or None,
            purpose=attempt.purpose if attempt else None,
        )

    def finish(self, *, error: str = "", invalid=False, cancelled=False):
        group = current_group()
        if not self.call_id:
            group.event("preparation_error", error=error, cancelled=cancelled)
            return
        if cancelled:
            status = "cancelled"
        elif invalid:
            status = "invalid"
        elif error:
            status = "interrupted" if self.received else "unknown"
        else:
            status = "completed"
        # Protect whole values before recording any fragments. Keep lengths in
        # order so the original stream can be split again without a second copy.
        text = "".join(self.chunks)
        calls = []
        for index, call in self.tools.items():
            if self.schemas and not call["name"]:
                group.mark_incomplete()
                arguments = SecretRedactor.REDACTED
            else:
                arguments = protected_arguments(call["arguments"], self.schemas.get(call["name"]))
            calls.append({**call, "index": index, "arguments": arguments})
        if not error and not calls and not text.strip():
            status = "empty"
        fields = {}
        if channel := _channel.get():
            if self.received:
                marker = "[INVALID RESPONSE FROM LLM]" if invalid else "[RESPONSE FROM LLM]"
                channel.write(f"{marker}\n{text}\n")
        else:
            fields["text"] = text
        group.event(
            "response",
            call_id=self.call_id,
            status=status,
            error=error or None,
            stop_reason=self.stop_reason,
            chunk_lengths=[len(part) for part in self.chunks],
            stream_order=self.stream_order if calls else None,
            tool_calls=calls,
            **fields,
        )


def _observe(method):
    @wraps(method)
    def observe(*args, **kwargs):
        trace = _active.get()
        if trace is None:
            return
        try:
            method(trace, *args, **kwargs)
        except Exception as exc:
            # Malformed provider data or a projection failure must never enter
            # the retry path or replace the provider's original exception.
            current_group().mark_incomplete()
            current_group().event("incomplete", call_id=trace.call_id, error=type(exc).__name__)

    return observe


@_observe
def _begin(trace: _Call, parameters: dict, attempt: UsageAttempt | None):
    trace.begin(parameters, attempt)


@_observe
def _finish(trace: _Call, error: BaseException | None = None):
    trace.finish(
        error=type(error).__name__ if error is not None else "",
        invalid=isinstance(error, (LlmStructuredOutputError, LlmToolProtocolError)),
        cancelled=error is not None and not isinstance(error, Exception),
    )


def log_provider(provider: str):
    def decorate(method):
        @wraps(method)
        def run(*args, **kwargs):
            if not current_group().enabled:
                return method(*args, **kwargs)
            trace = _Call(provider)
            token = _active.set(trace)
            try:
                result = method(*args, **kwargs)
            except BaseException as exc:
                _finish(exc)
                raise
            else:
                _finish()
                return result
            finally:
                _active.reset(token)
                # Traceback frames may outlive the SDK call. Keep no separate
                # copy of its unprotected fragments or schemas in the observer.
                trace.chunks.clear()
                trace.tools.clear()
                trace.schemas.clear()

        return run

    return decorate


def send_request(send: Callable, parameters: dict, attempt: UsageAttempt | None = None):
    _begin(parameters, attempt)
    return send(**parameters)


@_observe
def observe_text(trace: _Call, text: str, stop_reason=None):
    trace.received = True
    if isinstance(text, str) and text:
        trace.chunks.append(text)
        trace.stream_order.append(None)
    if stop_reason is not None:
        trace.stop_reason = stop_reason


@_observe
def observe_tool(trace: _Call, index, call_id, name, arguments):
    trace.received = True
    call = trace.tools.setdefault(index, {"id": "", "name": "", "arguments": "", "chunk_lengths": []})
    call["id"] = call_id or call["id"]
    call["name"] = name or call["name"]
    if isinstance(arguments, str):
        call["arguments"] += arguments
        call["chunk_lengths"].append(len(arguments))
        trace.stream_order.append(index)
    elif arguments is not None:
        call["arguments"] = arguments


@_observe
def observe_anthropic_message(trace: _Call, message, value):
    """Fill in fields absent from deltas, keeping the raw JSON if it was streamed."""
    trace.stop_reason = value(message, "stop_reason")
    trace.received = True
    use_final_text = not trace.chunks
    for index, block in enumerate(value(message, "content") or ()):
        if value(block, "type") == "text" and use_final_text:
            observe_text(value(block, "text") or "")
        if value(block, "type") == "tool_use":
            raw = trace.tools.get(index, {}).get("arguments")
            observe_tool(index, value(block, "id"), value(block, "name"), None if raw else value(block, "input"))
