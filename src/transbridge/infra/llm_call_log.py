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
from transbridge.infra.llm_log_projection import visible_request
from transbridge.infra.llm_structured_outputs import LlmStructuredOutputError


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
        self.chunks: list[str] = []
        self.received = False
        self.stop_reason = None

    def begin(self, parameters: dict):
        channel = _channel.get()
        previous = self.call_id
        if previous:
            self.finish(error="compatibility_retry")
        self.call_id = uuid4().hex
        self.chunks.clear()
        self.received = False
        self.stop_reason = None
        if channel is not None:
            previous = channel.attempts[-1] if channel.attempts else None
            channel.attempts.append(self.call_id)
            channel.write(f"[REQUEST TO LLM]\n[REQUEST ID] {self.call_id}\n")
        group = current_group()
        group.request(self.call_id, visible_request(parameters))
        group.event(
            "dispatch",
            provider=self.provider,
            call_id=self.call_id,
            retry_of=previous or None,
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
        text = "".join(self.chunks)
        if not error and not text.strip():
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
def _begin(trace: _Call, parameters: dict):
    trace.begin(parameters)


@_observe
def _finish(trace: _Call, error: BaseException | None = None):
    trace.finish(
        error=type(error).__name__ if error is not None else "",
        invalid=isinstance(error, LlmStructuredOutputError),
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
                # copy of the response in the observer.
                trace.chunks.clear()

        return run

    return decorate


def send_request(send: Callable, parameters: dict):
    _begin(parameters)
    return send(**parameters)


@_observe
def observe_text(trace: _Call, text: str, stop_reason=None):
    trace.received = True
    if isinstance(text, str) and text:
        trace.chunks.append(text)
    if stop_reason is not None:
        trace.stop_reason = stop_reason
