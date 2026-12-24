# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Shared provider contract and HTTP transport construction."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

import httpx

from transbridge.infra.llm_structured_outputs import extract_structured_output_directive

if TYPE_CHECKING:
    from transbridge.infra.llm_tool_calling import LlmToolDefinition, LlmTurn
    from transbridge.infra.llm_usage import SendPermit

# LLM API 调用通常需要 30-60+ 秒，httpx 默认 5s 超时会导致误报超时失败
_DEFAULT_TIMEOUT = httpx.Timeout(60.0, connect=10.0)
# SDK 内置重试次数默认值（429/5xx/连接错误自动重试）
DEFAULT_MAX_RETRIES = 2


def create_http_client() -> httpx.Client:
    return httpx.Client(timeout=_DEFAULT_TIMEOUT)


def reject_structured_output_tool_request(messages: list[dict]) -> None:
    """Keep Structured Outputs metadata out of the independent tool-calling protocol."""

    _clean_messages, output_schema = extract_structured_output_directive(messages)
    if output_schema is not None:
        raise ValueError("Structured Outputs and function calling cannot be combined in one LLM request")


class LLMClient(ABC):
    def close(self) -> None:
        """Release resources when a run-owned client will no longer be reused."""

    @abstractmethod
    def chat(self, messages: list[dict], max_tokens: int = 0) -> str:
        """发送消息并返回模型回复文本。max_tokens=0 表示自动。"""

    def chat_stream(self, messages: list[dict], max_tokens: int, chunk_callback) -> str:
        """流式调用，每收到一个 chunk 即调用 chunk_callback(text)，最终返回完整文本。
        默认实现：退化为普通 chat，一次性回调完整响应。子类可覆盖以实现真正的流式。
        """
        result = self.chat(messages, max_tokens)
        if result:
            chunk_callback(result)
        return result

    @property
    def supports_send_permit(self) -> bool:
        """The inherited text fallback cannot intercept SDK retries."""
        return type(self).chat_stream_with_tools is not LLMClient.chat_stream_with_tools

    def chat_stream_with_tools(
        self,
        messages: list[dict],
        max_tokens: int,
        tools: Sequence[LlmToolDefinition],
        chunk_callback: Callable[[str], None],
        *,
        usage_callback=None,
        purpose: str = "execution",
        send_permit: SendPermit | None = None,
    ) -> LlmTurn:
        """Stream a tool-aware turn, degrading to text for legacy clients."""
        from transbridge.infra.llm_tool_calling import LlmTurn

        if send_permit is not None:
            raise TypeError("Text fallback cannot enforce a per-attempt send_permit")
        return LlmTurn(text=self.chat_stream(messages, max_tokens, chunk_callback))

    def cancel(self) -> None:
        """中断当前进行中的请求（关闭 HTTP 连接），并重建客户端供后续使用。

        DESIGN LIMITATION (QA-007):
        - 调用 cancel() 时，chat()/chat_stream() 可能正在锁外执行 API 调用。
          关闭旧 HTTP 客户端会导致进行中的请求收到连接错误，
          调用方应捕获异常并妥善处理（Worker 线程在 on_error 回调中已处理）。
        - 此处的锁仅保证 _client/_http_client 引用的原子替换，
          但不阻止并发请求继续使用其已持有的旧客户端引用。
        """
