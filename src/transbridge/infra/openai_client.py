# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""OpenAI-compatible chat, Responses and streaming transport."""

from __future__ import annotations

from collections.abc import Callable, Sequence
import logging
import threading
from typing import TYPE_CHECKING

from transbridge.application.security.diagnostic_logging import client_diagnostic_redactor, credential_diagnostics
from transbridge.infra.llm_call_log import log_provider, observe_text, send_request
from transbridge.infra.llm_reasoning_protocols import (
    OpenAIReasoningProtocolMixin,
)
from transbridge.infra.llm_request_config import resolve_output_tokens
from transbridge.infra.llm_structured_outputs import (
    extract_structured_output_directive,
    raise_if_structured_output_unsupported,
)
from transbridge.infra.openai_responses_structured import (
    build_structured_response_kwargs,
    consume_structured_response_stream,
    validate_structured_response,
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

_OPENAI_CACHE_FIELDS = ("prompt_cache_key", "prompt_cache_options", "prompt_cache_breakpoint", "prompt_cache")


class OpenAICompatibleClient(OpenAIReasoningProtocolMixin, LLMClient):
    def close(self) -> None:
        self._http_client.close()

    def __init__(self, api_key: str, base_url: str, model: str, max_retries: int = DEFAULT_MAX_RETRIES):
        self._api_key = api_key
        self._base_url = base_url
        self._model = model
        self._max_retries = max_retries
        self._lock = threading.Lock()
        self._http_client = create_http_client()
        self._client = self._make_client()
        self._active_requests = 0

    def __repr__(self) -> str:
        masked = ("***" + self._api_key[-4:]) if len(self._api_key) > 4 else "***"
        endpoint = client_diagnostic_redactor(self).redact_text(self._base_url)
        return f"{type(self).__name__}(api_key={masked!r}, base_url={endpoint!r}, model={self._model!r})"

    def _make_client(self):
        from openai import OpenAI

        return OpenAI(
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
            logger.warning("Could not close cancelled OpenAI transport", exc_info=True)

    def chat(self, messages: list[dict], max_tokens: int = 0) -> str:
        return self._chat(messages, max_tokens, reasoning_patch=None)

    @credential_diagnostics
    @log_provider("openai")
    def _chat(self, messages: list[dict], max_tokens: int, *, reasoning_patch) -> str:
        from transbridge.infra.prompt_cache import (
            extract_prompt_cache_directives,
            is_cache_parameter_rejection,
            prepare_openai_chat_cache_request,
        )

        max_tokens = resolve_output_tokens("openai_compatible", max_tokens)
        with self._lock:
            client = self._client
            self._active_requests += 1
        output_schema = None
        try:
            clean_messages, output_schema = extract_structured_output_directive(messages)
            # 普通与流式共用同一转换器，避免缓存参数漂移。
            req = prepare_openai_chat_cache_request(
                model=self._model,
                base_url=self._base_url,
                messages=clean_messages,
            )
            if output_schema is not None:
                kwargs = build_structured_response_kwargs(
                    model=self._model,
                    messages=req["messages"],
                    output_schema=output_schema,
                    max_tokens=max_tokens,
                    reasoning_patch=reasoning_patch,
                    request_options=req["request_options"],
                )
                try:
                    resp = send_request(client.responses.create, kwargs)
                except Exception as exc:
                    if not req["request_options"] or not is_cache_parameter_rejection(exc, fields=_OPENAI_CACHE_FIELDS):
                        raise
                    clean, _ = extract_prompt_cache_directives(clean_messages)
                    retry_kwargs = build_structured_response_kwargs(
                        model=self._model,
                        messages=clean,
                        output_schema=output_schema,
                        max_tokens=max_tokens,
                        reasoning_patch=reasoning_patch,
                        request_options={},
                    )
                    logger.warning("OpenAI Responses 缓存参数被拒绝(%s)，降级为无缓存重试: model=%s", exc, self._model)
                    resp = send_request(client.responses.create, retry_kwargs)
                return validate_structured_response(resp, output_schema)

            kwargs: dict = dict(model=self._model, messages=req["messages"])
            if reasoning_patch is not None:
                kwargs.update(reasoning_patch.standard)
            extra_body = dict(req["request_options"])
            if reasoning_patch is not None:
                extra_body.update(reasoning_patch.extra_body)
            if extra_body:
                # request_options 含 prompt_cache_options 等非标准字段，走 extra_body，
                # 不污染标准参数。
                kwargs["extra_body"] = extra_body
            if max_tokens > 0:
                kwargs["max_tokens"] = max_tokens
            try:
                resp = send_request(client.chat.completions.create, kwargs)
            except Exception as exc:
                if req["request_options"] and is_cache_parameter_rejection(exc, fields=_OPENAI_CACHE_FIELDS):
                    clean, _ = extract_prompt_cache_directives(clean_messages)
                    retry_kwargs: dict = dict(model=self._model, messages=clean)
                    if reasoning_patch is not None:
                        retry_kwargs.update(reasoning_patch.standard)
                        if reasoning_patch.extra_body:
                            retry_kwargs["extra_body"] = dict(reasoning_patch.extra_body)
                    if max_tokens > 0:
                        retry_kwargs["max_tokens"] = max_tokens
                    logger.warning(
                        "OpenAI 缓存参数被拒绝(%s)，降级为无缓存重试: model=%s",
                        exc,
                        self._model,
                    )
                    resp = send_request(client.chat.completions.create, retry_kwargs)
                else:
                    raise
            choice = resp.choices[0]
            content = choice.message.content or ""
            observe_text(content, getattr(choice, "finish_reason", None))
            return content
        except Exception as exc:
            if output_schema is not None:
                raise_if_structured_output_unsupported(exc, provider="openai")
            logger.exception("OpenAI chat() 调用失败: model=%s, messages_count=%d", self._model, len(messages))
            raise
        finally:
            with self._lock:
                self._active_requests -= 1

    def chat_stream(self, messages: list[dict], max_tokens: int, chunk_callback) -> str:
        return self._chat_stream(messages, max_tokens, chunk_callback, reasoning_patch=None)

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
        from transbridge.infra.openai_tool_calling import chat_stream_with_tools

        max_tokens = resolve_output_tokens("openai_compatible", max_tokens)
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

    @credential_diagnostics
    @log_provider("openai")
    def _chat_stream(self, messages: list[dict], max_tokens: int, chunk_callback, *, reasoning_patch) -> str:
        from transbridge.infra.prompt_cache import (
            extract_prompt_cache_directives,
            is_cache_parameter_rejection,
            prepare_openai_chat_cache_request,
        )

        max_tokens = resolve_output_tokens("openai_compatible", max_tokens)
        with self._lock:
            client = self._client
            self._active_requests += 1
        output_schema = None
        try:
            clean_messages, output_schema = extract_structured_output_directive(messages)
            # 与 chat() 共用同一转换器。
            req = prepare_openai_chat_cache_request(
                model=self._model,
                base_url=self._base_url,
                messages=clean_messages,
            )
            if output_schema is not None:
                kwargs = build_structured_response_kwargs(
                    model=self._model,
                    messages=req["messages"],
                    output_schema=output_schema,
                    max_tokens=max_tokens,
                    reasoning_patch=reasoning_patch,
                    request_options=req["request_options"],
                    stream=True,
                )
                try:
                    stream = send_request(client.responses.create, kwargs)
                except Exception as exc:
                    if not req["request_options"] or not is_cache_parameter_rejection(exc, fields=_OPENAI_CACHE_FIELDS):
                        raise
                    clean, _ = extract_prompt_cache_directives(clean_messages)
                    retry_kwargs = build_structured_response_kwargs(
                        model=self._model,
                        messages=clean,
                        output_schema=output_schema,
                        max_tokens=max_tokens,
                        reasoning_patch=reasoning_patch,
                        request_options={},
                        stream=True,
                    )
                    logger.warning(
                        "OpenAI Responses 流式缓存参数被拒绝(%s)，降级为无缓存重试: model=%s", exc, self._model
                    )
                    stream = send_request(client.responses.create, retry_kwargs)
                full_text, terminal_response = consume_structured_response_stream(stream, chunk_callback)
                return validate_structured_response(terminal_response, output_schema, raw_text=full_text)

            kwargs: dict = dict(model=self._model, messages=req["messages"], stream=True)
            if reasoning_patch is not None:
                kwargs.update(reasoning_patch.standard)
            extra_body = dict(req["request_options"])
            if reasoning_patch is not None:
                extra_body.update(reasoning_patch.extra_body)
            if extra_body:
                kwargs["extra_body"] = extra_body
            if max_tokens > 0:
                kwargs["max_tokens"] = max_tokens
            try:
                stream = send_request(client.chat.completions.create, kwargs)
            except Exception as exc:
                if req["request_options"] and is_cache_parameter_rejection(exc, fields=_OPENAI_CACHE_FIELDS):
                    clean, _ = extract_prompt_cache_directives(clean_messages)
                    retry_kwargs: dict = dict(model=self._model, messages=clean, stream=True)
                    if reasoning_patch is not None:
                        retry_kwargs.update(reasoning_patch.standard)
                        if reasoning_patch.extra_body:
                            retry_kwargs["extra_body"] = dict(reasoning_patch.extra_body)
                    if max_tokens > 0:
                        retry_kwargs["max_tokens"] = max_tokens
                    logger.warning(
                        "OpenAI chat_stream 缓存参数被拒绝(%s)，降级为无缓存重试: model=%s",
                        exc,
                        self._model,
                    )
                    stream = send_request(client.chat.completions.create, retry_kwargs)
                else:
                    raise
            full_text = ""
            with stream as chunks:
                for chunk in chunks:
                    choice = chunk.choices[0]
                    delta = choice.delta.content or ""
                    observe_text(delta, getattr(choice, "finish_reason", None))
                    if delta:
                        full_text += delta
                        chunk_callback(delta)
        except Exception as exc:
            if output_schema is not None:
                raise_if_structured_output_unsupported(exc, provider="openai")
            logger.exception("OpenAI chat_stream() 调用失败: model=%s, messages_count=%d", self._model, len(messages))
            raise
        finally:
            with self._lock:
                self._active_requests -= 1
        return full_text
