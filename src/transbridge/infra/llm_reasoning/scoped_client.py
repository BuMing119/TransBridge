# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
import logging
import threading

from .capability import (
    ReasoningCapabilityKey,
    ReasoningCapabilityStatus,
    ReasoningIntent,
)
from .manager import FOREGROUND_PROBE_WAIT_SECONDS, ReasoningCapabilityManager, get_default_reasoning_manager

logger = logging.getLogger(__name__)


class ReasoningScopedLLMClient:
    """Decorate one workflow's calls with a reasoning intent when proven safe."""

    def __init__(
        self,
        delegate: object,
        key: ReasoningCapabilityKey,
        intent: ReasoningIntent,
        *,
        manager: ReasoningCapabilityManager | None = None,
    ) -> None:
        self._delegate = delegate
        self._key = key
        self._intent = intent
        self._manager = manager or get_default_reasoning_manager()
        self._detector = getattr(delegate, "detect_reasoning_capability", None)
        self._probe_wait_lock = threading.Lock()
        self._probe_wait_consumed = False
        if intent is not ReasoningIntent.INHERIT:
            self._manager.schedule(key, self._detector if callable(self._detector) else None)

    @property
    def delegate(self) -> object:
        return self._delegate

    @property
    def reasoning_intent(self) -> ReasoningIntent:
        return self._intent

    def chat(self, messages: list[dict], max_tokens: int = 0) -> str:
        return self._call("chat", messages, max_tokens)

    def chat_stream(self, messages: list[dict], max_tokens: int, chunk_callback) -> str:
        emitted_chunk = False

        def forward_chunk(text: str) -> None:
            nonlocal emitted_chunk
            emitted_chunk = True
            chunk_callback(text)

        return self._call("chat_stream", messages, max_tokens, forward_chunk, can_retry=lambda: not emitted_chunk)

    def cancel(self) -> None:
        cancel = getattr(self._delegate, "cancel", None)
        if callable(cancel):
            cancel()

    def _call(self, method: str, *args, can_retry: Callable[[], bool] | None = None) -> str:
        inherited = getattr(self._delegate, method)
        if self._intent is ReasoningIntent.INHERIT:
            return inherited(*args)
        detector = self._detector if callable(self._detector) else None
        with self._probe_wait_lock:
            wait_seconds = FOREGROUND_PROBE_WAIT_SECONDS if not self._probe_wait_consumed else 0.0
            self._probe_wait_consumed = True
        capability = self._manager.resolve(self._key, detector, wait_seconds=wait_seconds)
        controlled = getattr(self._delegate, f"{method}_with_reasoning", None)
        patch_builder = getattr(self._delegate, "build_reasoning_patch", None)
        if capability.status is not ReasoningCapabilityStatus.SUPPORTED or not callable(controlled):
            return inherited(*args)
        patch = patch_builder(capability, self._intent) if callable(patch_builder) else None
        if patch is None:
            return inherited(*args)
        try:
            return controlled(*args, patch)
        except Exception as exc:
            rejection = getattr(self._delegate, "is_reasoning_control_rejection", None)
            if not callable(rejection) or not rejection(exc, patch):
                raise
            self._manager.mark_indeterminate(self._key)
            if can_retry is not None and not can_retry():
                raise
            logger.warning(
                "已缓存的 LLM 思考控制被 Provider 拒绝，暂缓重探测并继承重试: protocol=%s, model=%s",
                self._key.protocol,
                self._key.model,
            )
            return inherited(*args)


def with_reasoning_intent(
    delegate: object,
    config: object,
    intent: ReasoningIntent,
    *,
    manager: ReasoningCapabilityManager | None = None,
) -> object:
    if intent is ReasoningIntent.INHERIT:
        return delegate
    # A provider with a live model catalog resolves the intent inside the
    # authenticated request, without probing or persisting HTTP capabilities.
    if callable(getattr(type(delegate), "with_reasoning_intent", None)):
        return delegate.with_reasoning_intent(intent)
    return ReasoningScopedLLMClient(
        delegate,
        ReasoningCapabilityKey.from_config(config),
        intent,
        manager=manager,
    )
