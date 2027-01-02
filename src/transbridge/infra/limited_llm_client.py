# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Concurrency-limited transparent decorator for :class:`LLMClient`."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
import threading
import time

from transbridge.application.translation.ai_request_budget import (
    AiRequestBudget,
    AiRequestCancelledError,
    EventState,
)
from transbridge.infra.llm_client import LLMClient
from transbridge.infra.llm_usage import SendPermit, UsageAttempt, supports_send_permit, usage_options
from transbridge.infra.prepared_llm_request import PreparedLlmRequest


@dataclass(frozen=True, slots=True)
class LimitedLlmCallMetrics:
    admission_wait_ms: int
    in_flight_at_admission: int
    peak_in_flight: int
    preparation_wait_ms: int = 0
    preparation_ms: int = 0


class LimitedLLMClient(LLMClient):
    """Acquire a shared run budget around each logical LLM call.

    Multiple decorators can share the same ``AiRequestBudget``.  ``cancel`` is
    forwarded to the provider and also invalidates calls that were already
    waiting in this decorator, while calls started after cancellation may use
    the rebuilt delegate client as required by the ``LLMClient`` contract.
    """

    def __init__(
        self,
        delegate: LLMClient,
        budget: AiRequestBudget,
        *,
        cancel_event: EventState | None = None,
        pause_event: EventState | None = None,
        lane_key: Hashable | None = None,
    ) -> None:
        # A cancellable transport can observe the task even during blocking
        # non-streaming calls such as dialogue term extraction.
        if cancel_event is not None and callable(getattr(type(delegate), "with_cancel_event", None)):
            delegate = delegate.with_cancel_event(cancel_event)
        self._delegate = delegate
        self._budget = budget
        self._cancel_event = cancel_event
        self._pause_event = pause_event
        self._lane_key = lane_key
        self._cancel_lock = threading.Lock()
        self._cancel_generation = 0
        self._call_state = threading.local()

    @property
    def delegate(self) -> LLMClient:
        return self._delegate

    @property
    def budget(self) -> AiRequestBudget:
        return self._budget

    @property
    def last_call_metrics(self) -> LimitedLlmCallMetrics | None:
        return getattr(self._call_state, "metrics", None)

    def chat(self, messages: list[dict], max_tokens: int = 0) -> str:
        self._call_state.metrics = None
        generation = self._generation()
        with self._acquire(generation):
            self._raise_if_cancelled(generation)
            return self._delegate.chat(messages, max_tokens)

    def chat_prepared(
        self,
        messages_factory: Callable[[], list[dict]] | PreparedLlmRequest,
        max_tokens: int = 0,
    ) -> str:
        """Prepare outside request admission, then finalize just before calling."""

        self._call_state.metrics = None
        generation = self._generation()
        finalize = self._prepare(messages_factory, generation)
        with self._acquire(generation):
            self._raise_if_cancelled(generation)
            messages = finalize()
            self._raise_if_cancelled(generation)
            return self._delegate.chat(messages, max_tokens)

    def chat_stream(self, messages: list[dict], max_tokens: int, chunk_callback) -> str:
        self._call_state.metrics = None
        generation = self._generation()
        with self._acquire(generation):
            self._raise_if_cancelled(generation)
            return self._delegate.chat_stream(messages, max_tokens, chunk_callback)

    def chat_stream_prepared(
        self,
        messages_factory: Callable[[], list[dict]] | PreparedLlmRequest,
        max_tokens: int,
        chunk_callback,
    ) -> str:
        """Streaming counterpart of :meth:`chat_prepared`."""

        self._call_state.metrics = None
        generation = self._generation()
        finalize = self._prepare(messages_factory, generation)
        with self._acquire(generation):
            self._raise_if_cancelled(generation)
            messages = finalize()
            self._raise_if_cancelled(generation)
            return self._delegate.chat_stream(messages, max_tokens, chunk_callback)

    @property
    def supports_send_permit(self) -> bool:
        return supports_send_permit(self._delegate.chat_stream_with_tools)

    def chat_stream_with_tools(
        self,
        messages,
        max_tokens,
        tools,
        chunk_callback,
        *,
        usage_callback=None,
        purpose: str = "execution",
        send_permit: SendPermit | None = None,
    ):
        """Queue each native attempt separately, retaining the legacy logical-call path."""

        self._call_state.metrics = None
        generation = self._generation()
        method = self._delegate.chat_stream_with_tools
        options = usage_options(method, usage_callback=usage_callback, purpose=purpose)
        if self.supports_send_permit:
            return method(
                messages,
                max_tokens,
                tools,
                chunk_callback,
                send_permit=lambda attempt: self._admit_attempt(generation, attempt, send_permit),
                **options,
            )
        if send_permit is not None:
            raise TypeError("The wrapped LLM client cannot enforce a per-attempt send_permit")
        with self._acquire(generation):
            self._raise_if_cancelled(generation)
            return method(messages, max_tokens, tools, chunk_callback, **options)

    @contextmanager
    def _admit_attempt(self, generation: int, attempt: UsageAttempt, permit: SendPermit | None) -> Iterator[None]:
        with self._acquire(generation):
            self._raise_if_cancelled(generation)
            with permit(attempt) if permit is not None else nullcontext():
                self._raise_if_cancelled(generation)
                yield

    def cancel(self) -> None:
        # Advance first so waiting callers cannot start while provider
        # cancellation/recreation is in progress.
        with self._cancel_lock:
            self._cancel_generation += 1
        self._budget.notify_state_changed()
        self._delegate.cancel()

    def _generation(self) -> int:
        with self._cancel_lock:
            return self._cancel_generation

    def _prepare(
        self, messages_factory: Callable[[], list[dict]] | PreparedLlmRequest, generation: int
    ) -> Callable[[], list[dict]]:
        started = time.perf_counter()
        with self._budget.acquire_preparation(
            cancel_event=self._cancel_event,
            pause_event=self._pause_event,
            is_cancelled=lambda: self._generation_changed(generation),
            lane_key=self._lane_key,
        ):
            admitted = time.perf_counter()
            self._raise_if_cancelled(generation)
            try:
                if isinstance(messages_factory, PreparedLlmRequest):
                    prepared = messages_factory.prepare()

                    def finalize() -> list[dict]:
                        return messages_factory.finalize(prepared)

                else:
                    messages = messages_factory()

                    def finalize() -> list[dict]:
                        return messages

                self._raise_if_cancelled(generation)
                return finalize
            finally:
                self._call_state.metrics = LimitedLlmCallMetrics(
                    admission_wait_ms=0,
                    in_flight_at_admission=0,
                    peak_in_flight=self._budget.snapshot().peak_in_flight,
                    preparation_wait_ms=round((admitted - started) * 1000),
                    preparation_ms=round((time.perf_counter() - admitted) * 1000),
                )

    def _acquire(self, generation: int):
        started = time.perf_counter()
        lease = self._budget.acquire(
            cancel_event=self._cancel_event,
            pause_event=self._pause_event,
            is_cancelled=lambda: self._generation_changed(generation),
            lane_key=self._lane_key,
        )
        snapshot = self._budget.snapshot()
        prior = self.last_call_metrics or LimitedLlmCallMetrics(0, 0, 0)
        self._call_state.metrics = replace(
            prior,
            admission_wait_ms=round((time.perf_counter() - started) * 1000),
            in_flight_at_admission=snapshot.in_flight,
            peak_in_flight=snapshot.peak_in_flight,
        )
        return lease

    def _generation_changed(self, generation: int) -> bool:
        with self._cancel_lock:
            return generation != self._cancel_generation

    def _raise_if_cancelled(self, generation: int) -> None:
        if self._cancel_event is not None and self._cancel_event.is_set():
            raise AiRequestCancelledError("AI request cancelled before provider call")
        if self._generation_changed(generation):
            raise AiRequestCancelledError("AI request cancelled before provider call")


__all__ = ["LimitedLLMClient", "LimitedLlmCallMetrics"]
