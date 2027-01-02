# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Text-only LLM adapter. One chat call owns one ephemeral thread and turn."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from threading import Event, Lock
from weakref import finalize

from transbridge.application.translation.ai_request_budget import AiRequestCancelledError, EventState
from transbridge.infra.codex_workflow_log import codex_workflow_log
from transbridge.infra.llm_reasoning import ReasoningIntent
from transbridge.infra.llm_structured_outputs import (
    LlmStructuredOutputTruncatedError,
    extract_structured_output_directive,
    validate_structured_output,
)
from transbridge.infra.llm_transport import LLMClient
from transbridge.infra.token_counting import TiktokenContentTokenCounter

from .errors import CodexError
from .output import CodexOutput
from .pool import CodexProcessPool
from .session import CodexSession, open_session


@dataclass(frozen=True)
class _Cancellation:
    generation: Event
    task: EventState | None

    def is_set(self) -> bool:
        return self.generation.is_set() or (self.task is not None and self.task.is_set())


class _Lifetime:
    """All request-scoped views share client cancellation without sharing messages."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._generation = Event()
        self._closed = False
        self.pool = CodexProcessPool()
        # A scoped view may outlive its original client. Dispose only when the
        # last view is gone, even for legacy callers that never call close().
        self._dispose = finalize(self, self.pool.close)

    def capture(self, task: EventState | None) -> _Cancellation:
        with self._lock:
            if self._closed:
                raise RuntimeError("Codex client is closed")
            return _Cancellation(self._generation, task)

    def cancel(self, *, close: bool = False) -> None:
        with self._lock:
            self._closed |= close
            self._generation.set()
            self._generation = Event()
        if close:
            self._dispose()
        else:
            self.pool.release_idle()


def _text_parts(messages: list[dict]) -> tuple[str, str]:
    instructions, inputs = [], []
    for message in messages:
        text = message.get("content")
        if not isinstance(text, str) or message.get("tool_calls"):
            raise ValueError("Codex 工作流仅支持纯文本消息。")
        if message.get("role") == "system" and not inputs:
            instructions.append(text)
        elif message.get("role") == "user":
            inputs.append(text)
        else:
            raise ValueError("Codex 工作流仅支持前置系统提示和本次用户输入。")
    if not any(text.strip() for text in inputs):
        raise ValueError("Codex 工作流输入不能为空。")
    return "\n\n".join(instructions), "\n\n".join(inputs)


def _turn(session: CodexSession, text: str, schema, callback: Callable[[str], None]) -> str:
    params = {
        "threadId": session.thread_id,
        "input": [{"type": "text", "text": text}],
        "environments": [],
        "effort": session.effort,
        "serviceTierForTurn": "default",
    }
    if schema is not None:
        params["outputSchema"] = schema.schema
    rpc = session.rpc
    turn = rpc.call("turn/start", params).get("turn") or {}
    turn_id = turn.get("id")
    if not isinstance(turn_id, str) or not turn_id:
        raise CodexError("Codex 未返回有效的轮次 ID。")
    output = CodexOutput(session.thread_id, turn_id, callback)
    try:
        while True:
            answer = output.accept(rpc.receive())
            if answer is not None:
                return answer
    except Exception:
        rpc.interrupt(session.thread_id, turn_id)
        raise


@dataclass(frozen=True, slots=True)
class CodexClient(LLMClient):
    model: str
    timeout: float = 180
    _intent: ReasoningIntent = ReasoningIntent.INHERIT
    _task: EventState | None = field(default=None, repr=False)
    _lifetime: _Lifetime = field(default_factory=_Lifetime, repr=False)

    def with_reasoning_intent(self, intent: ReasoningIntent) -> CodexClient:
        return replace(self, _intent=intent)

    def with_cancel_event(self, event: EventState) -> CodexClient:
        return replace(self, _task=event)

    def chat(self, messages: list[dict], max_tokens: int = 0) -> str:
        return self._run(messages, max_tokens, lambda _: None, self._intent)

    def chat_stream(self, messages: list[dict], max_tokens: int, chunk_callback) -> str:
        return self._run(messages, max_tokens, chunk_callback, self._intent)

    @property
    def supports_send_permit(self) -> bool:
        return False

    def chat_stream_with_tools(self, messages, max_tokens, tools, chunk_callback, **kwargs):
        raise ValueError("Codex 工作流不支持工具调用。")

    def cancel(self) -> None:
        self._lifetime.cancel()

    def release_idle(self) -> None:
        """Release subprocesses at a run boundary without invalidating the client."""
        self._lifetime.pool.release_idle()

    def close(self) -> None:
        self._lifetime.cancel(close=True)

    def _run(self, messages: list[dict], max_tokens: int, chunk_callback, intent: ReasoningIntent) -> str:
        cancelled = self._lifetime.capture(self._task)
        if not self.model.strip() or type(max_tokens) is not int or max_tokens < 0:
            raise ValueError("请指定 Codex 模型和有效的输出上限。")
        clean, schema = extract_structured_output_directive(messages)
        instructions, text = _text_parts(clean)
        with (
            open_session(
                cancelled=cancelled,
                timeout=self.timeout,
                model=self.model,
                instructions=instructions,
                intent=intent,
                pool=self._lifetime.pool,
            ) as session,
            codex_workflow_log(
                messages,
                max_tokens,
                chunk_callback if not max_tokens else None,
                model=self.model,
                effort=session.effort,
            ) as on_chunk,
        ):
            answer = _turn(session, text, schema, on_chunk)
            if cancelled.is_set():
                raise AiRequestCancelledError("Codex request cancelled")
            # The log can show verified text immediately. Do not feed a potentially
            # over-limit answer to the business parser's partial-recovery path.
            if max_tokens and TiktokenContentTokenCounter(self.model).count(answer).tokens > max_tokens:
                raise LlmStructuredOutputTruncatedError("Codex 回复超过本地输出 Token 上限。")
            result = validate_structured_output(answer, schema) if schema is not None else answer
            if max_tokens:
                chunk_callback(result)
        if cancelled.is_set():
            raise AiRequestCancelledError("Codex request cancelled")
        return result
