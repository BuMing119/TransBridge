# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Anthropic messages and streaming transport."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import ExitStack
import logging
import threading
from typing import TYPE_CHECKING

import httpx

from transbridge.application.security.diagnostic_logging import credential_diagnostics
from transbridge.infra.llm_call_log import log_provider, observe_text, send_request
from transbridge.infra.llm_reasoning_protocols import (
    AnthropicReasoningProtocolMixin,
)
from transbridge.infra.llm_request_config import resolve_anthropic_endpoint, resolve_output_tokens
from transbridge.infra.llm_structured_outputs import (
    anthropic_output_config,
    ensure_anthropic_structured_output_completion,
    extract_structured_output_directive,
    raise_if_structured_output_unsupported,
    validate_structured_output,
)

if TYPE_CHECKING:
    from transbridge.infra.llm_tool_calling import LlmToolDefinition, LlmTurn
    from transbridge.infra.llm_usage import SendPermit

from transbridge.infra.llm_transport import (
    DEFAULT_MAX_RETRIES,
    LLMClient,
    create_http_client,
    reject_structured_output_tool_request,
)

logger = logging.getLogger("transbridge.infra.llm_client")

_ANTHROPIC_CACHE_FIELDS = ("cache_control",)


def _is_system_blocks_unsupported(exc: Exception) -> bool:
    """判断 Anthropic 异常是否为「老版本 SDK 不支持 system 为 content blocks 列表」。

    老版本 SDK 会在本地（联网前）因 system 为 list 而抛非 HTTP 校验错误；
    网络/HTTP/状态类错误不算，交给上层原样上抛。
    """
    if isinstance(exc, httpx.HTTPError):
        return False
    if getattr(exc, "status_code", None) is not None:
        return False
    return "system" in str(exc).lower()


def _has_anthropic_cache_control(system_blocks: list[dict]) -> bool:
    return any(isinstance(block, dict) and "cache_control" in block for block in system_blocks)


def _anthropic_system_text(system_blocks: list[dict]) -> str:
    return "\n".join(
        block.get("text", "") for block in system_blocks if isinstance(block, dict) and block.get("type") == "text"
    )


class AnthropicClient(AnthropicReasoningProtocolMixin, LLMClient):
    def close(self) -> None:
        self._http_client.close()

    def __init__(
        self, api_key: str, model: str, max_retries: int = DEFAULT_MAX_RETRIES, *, base_url: str | None = None
    ):
        self._api_key = api_key
        self._model = model
        self._base_url = resolve_anthropic_endpoint(base_url)
        self._max_retries = max_retries
        self._lock = threading.Lock()
        self._http_client = create_http_client()
        self._client = self._make_client()
        self._active_requests = 0

    def __repr__(self) -> str:
        masked = ("***" + self._api_key[-4:]) if len(self._api_key) > 4 else "***"
        return f"{type(self).__name__}(api_key={masked!r}, model={self._model!r})"

    def _make_client(self):
        import anthropic

        return anthropic.Anthropic(
            api_key=self._api_key,
            base_url=self._base_url,
            http_client=self._http_client,
            max_retries=self._max_retries,
        )

    def cancel(self) -> None:
        with self._lock:
            old_http = self._http_client
            self._http_client = create_http_client()
            self._client = self._make_client()
        # Cancellation deliberately interrupts old requests; new calls already
        # use the replacement transport captured under the lock above.
        try:
            old_http.close()
        except Exception:
            logger.warning("Could not close cancelled Anthropic transport", exc_info=True)

    def chat(self, messages: list[dict], max_tokens: int = 0) -> str:
        return self._chat(messages, max_tokens, reasoning_patch=None)

    @credential_diagnostics
    @log_provider("anthropic")
    def _chat(self, messages: list[dict], max_tokens: int, *, reasoning_patch) -> str:
        from transbridge.infra.prompt_cache import build_anthropic_system_blocks, is_cache_parameter_rejection

        max_tokens = resolve_output_tokens("anthropic", max_tokens)
        with self._lock:
            client = self._client
            self._active_requests += 1
        output_schema = None
        try:
            clean_messages, output_schema = extract_structured_output_directive(messages)
            # 普通与流式共用同一转换器：把内部指令 system 消息转为
            # 带 ephemeral cache_control 的 content blocks + user_messages。
            system_blocks, user_messages = build_anthropic_system_blocks(
                clean_messages,
                model=self._model,
                base_url=getattr(self, "_base_url", ""),
            )
            kwargs: dict = dict(
                model=self._model,
                max_tokens=max_tokens,
                messages=user_messages,
            )
            if system_blocks:
                kwargs["system"] = system_blocks
            if reasoning_patch is not None:
                kwargs.update(reasoning_patch.standard)
            if output_schema is not None:
                kwargs["output_config"] = {**kwargs.get("output_config", {}), **anthropic_output_config(output_schema)}
            try:
                resp = send_request(client.messages.create, kwargs)
            except Exception as exc:
                if _has_anthropic_cache_control(system_blocks) and is_cache_parameter_rejection(
                    exc, fields=_ANTHROPIC_CACHE_FIELDS
                ):
                    no_cache_blocks, no_cache_messages = build_anthropic_system_blocks(
                        clean_messages,
                        model=self._model,
                        enable_cache=False,
                    )
                    retry_kwargs = {
                        **kwargs,
                        "system": no_cache_blocks,
                        "messages": no_cache_messages,
                    }
                    logger.warning(
                        "Anthropic 缓存参数被拒绝(%s)，降级为无缓存重试: model=%s",
                        exc,
                        self._model,
                    )
                    resp = send_request(client.messages.create, retry_kwargs)
                # 老版本 SDK 不支持 system 为 content blocks 列表时，降级为字符串重试一次。
                elif _is_system_blocks_unsupported(exc) and system_blocks:
                    kwargs["system"] = _anthropic_system_text(system_blocks)
                    logger.warning(
                        "Anthropic 不支持 system content blocks，降级为字符串 system 重试: model=%s",
                        self._model,
                    )
                    resp = send_request(client.messages.create, kwargs)
                else:
                    raise
            if output_schema is None:
                content = next((block.text for block in resp.content if getattr(block, "type", "text") == "text"), "")
                observe_text(content, getattr(resp, "stop_reason", None))
                return content
            content = "".join(
                block.text
                for block in resp.content
                if getattr(block, "type", None) == "text" and getattr(block, "text", None)
            )
            observe_text(content, getattr(resp, "stop_reason", None))
            ensure_anthropic_structured_output_completion(stop_reason=getattr(resp, "stop_reason", None))
            return validate_structured_output(content, output_schema)
        except Exception as exc:
            if output_schema is not None and (
                reasoning_patch is None or not self.is_reasoning_control_rejection(exc, reasoning_patch)
            ):
                raise_if_structured_output_unsupported(exc, provider="anthropic")
            logger.exception("Anthropic chat() 调用失败: model=%s, messages_count=%d", self._model, len(messages))
            raise
        finally:
            with self._lock:
                self._active_requests -= 1

    def chat_stream(self, messages: list[dict], max_tokens: int, chunk_callback) -> str:
        return self._chat_stream(messages, max_tokens, chunk_callback, reasoning_patch=None)

    @credential_diagnostics
    @log_provider("anthropic")
    def _chat_stream(self, messages: list[dict], max_tokens: int, chunk_callback, *, reasoning_patch) -> str:
        from transbridge.infra.prompt_cache import build_anthropic_system_blocks, is_cache_parameter_rejection

        max_tokens = resolve_output_tokens("anthropic", max_tokens)
        with self._lock:
            client = self._client
            self._active_requests += 1
        output_schema = None
        try:
            clean_messages, output_schema = extract_structured_output_directive(messages)
            # 与 chat() 共用同一转换器。
            system_blocks, user_messages = build_anthropic_system_blocks(
                clean_messages,
                model=self._model,
                base_url=getattr(self, "_base_url", ""),
            )
            kwargs: dict = dict(
                model=self._model,
                max_tokens=max_tokens,
                messages=user_messages,
            )
            if system_blocks:
                kwargs["system"] = system_blocks
            if reasoning_patch is not None:
                kwargs.update(reasoning_patch.standard)
            if output_schema is not None:
                kwargs["output_config"] = {**kwargs.get("output_config", {}), **anthropic_output_config(output_schema)}

            full_text = ""
            with ExitStack() as streams:
                try:
                    stream = streams.enter_context(send_request(client.messages.stream, kwargs))
                except Exception as exc:
                    if _has_anthropic_cache_control(system_blocks) and is_cache_parameter_rejection(
                        exc, fields=_ANTHROPIC_CACHE_FIELDS
                    ):
                        kwargs["system"], kwargs["messages"] = build_anthropic_system_blocks(
                            clean_messages, model=self._model, enable_cache=False
                        )
                        logger.warning("Anthropic 流式缓存参数被拒绝(%s)，降级重试: model=%s", exc, self._model)
                    elif _is_system_blocks_unsupported(exc) and system_blocks:
                        kwargs["system"] = _anthropic_system_text(system_blocks)
                        logger.warning("Anthropic 流式改用字符串 system 重试: model=%s", self._model)
                    else:
                        raise
                    stream = streams.enter_context(send_request(client.messages.stream, kwargs))
                for chunk in stream.text_stream:
                    observe_text(chunk)
                    full_text += chunk
                    chunk_callback(chunk)
                if output_schema is not None:
                    stop_reason = getattr(stream.get_final_message(), "stop_reason", None)
            if output_schema is not None:
                ensure_anthropic_structured_output_completion(stop_reason=stop_reason)
                return validate_structured_output(full_text, output_schema)
        except Exception as exc:
            if output_schema is not None and (
                reasoning_patch is None or not self.is_reasoning_control_rejection(exc, reasoning_patch)
            ):
                raise_if_structured_output_unsupported(exc, provider="anthropic")
            logger.exception(
                "Anthropic chat_stream() 调用失败: model=%s, messages_count=%d",
                self._model,
                len(messages),
            )
            raise
        finally:
            with self._lock:
                self._active_requests -= 1
        return full_text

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
        from transbridge.infra.anthropic_tool_calling import chat_stream_with_tools

        reject_structured_output_tool_request(messages)
        return chat_stream_with_tools(
            self,
            messages,
            max_tokens,
            tools,
            chunk_callback,
            usage_callback=usage_callback,
            purpose=purpose,
            send_permit=send_permit,
        )
