# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Transparent LLM client wrapper that persists request and response details."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import nullcontext
from itertools import count
import json
import logging
from typing import Any

from transbridge.application.local_logs import bind_group, current_group, safe_text
from transbridge.application.security import SecretRedactor, diagnostic_exception_text, project_business_data
from transbridge.application.security.diagnostic_logging import (
    client_diagnostic_redactor,
    credential_diagnostics,
    protect_client_credentials,
)
from transbridge.infra.llm_call_log import workflow_channel
from transbridge.infra.llm_client import LLMClient
from transbridge.infra.prepared_llm_request import PreparedLlmRequest

from .workflow_log_store import WorkflowLogStore

_logger = logging.getLogger(__name__)


class WorkflowLoggingLLMClient(LLMClient):
    """Delegate LLM calls unchanged while recording each call in its own log."""

    def __init__(
        self,
        delegate: LLMClient,
        store: WorkflowLogStore,
        *,
        channel_prefix: str = "llm_call",
        grouped: bool = False,
    ) -> None:
        self._delegate = delegate
        self._store = store
        self._channel_prefix = channel_prefix
        self._grouped = grouped
        self._fallback_numbers = count(1)
        if getattr(store, "group", None) is not None:
            protect_client_credentials(delegate, store.group.protect_credentials)

    def chat(self, messages: list[dict], max_tokens: int = 0) -> str:
        return self._execute(messages, max_tokens)

    def chat_prepared(
        self, messages_factory: Callable[[], list[dict]] | PreparedLlmRequest, max_tokens: int = 0
    ) -> str:
        return self._execute(messages_factory, max_tokens, prepared=True)

    def chat_stream(self, messages: list[dict], max_tokens: int, chunk_callback) -> str:
        return self._execute(messages, max_tokens, callback=chunk_callback)

    def chat_stream_prepared(
        self,
        messages_factory: Callable[[], list[dict]] | PreparedLlmRequest,
        max_tokens: int,
        chunk_callback,
    ) -> str:
        return self._execute(messages_factory, max_tokens, prepared=True, callback=chunk_callback)

    def cancel(self) -> None:
        self._delegate.cancel()

    @credential_diagnostics
    def _execute(self, request, max_tokens, *, prepared=False, callback=None):
        reserve = getattr(self._store, "reserve_call", None)
        number = reserve(self._channel_prefix) if reserve else next(self._fallback_numbers)
        channel = self._channel_prefix if self._grouped else f"{self._channel_prefix}_{number:03d}"
        self._safe_write_chunk(channel, f"[CALL {number:03d}]\n")
        group = getattr(self._store, "group", None)
        context = bind_group(group, channel=channel, call_number=number) if group is not None else nullcontext()
        try:
            with context, workflow_channel(lambda text: self._safe_write_chunk(channel, text)) as logged:
                return self._invoke(logged, channel, request, max_tokens, prepared, callback)
        finally:
            try:
                self._write_budget_metrics(channel)
            except Exception as exc:
                _logger.warning("无法记录模型请求用量 (%s)", type(exc).__name__)
            self._safe_write_chunk(channel, "\n[END CALL]\n\n")
            try:
                self._store.close_channel(channel)
            except Exception as exc:
                _logger.warning("关闭 LLM 调用日志失败，保留模型调用结果: %s", exc)

    def _invoke(self, logged, channel, request, max_tokens, prepared, callback):
        messages = None if prepared else request
        chunks = []

        def capture(value):
            nonlocal messages
            messages = value
            return value

        def record_chunk(chunk):
            if not logged.attempts:
                chunks.append(chunk)
            callback(chunk)

        def write_fallback():
            # Legacy/custom clients do not expose an SDK boundary. Retain the
            # original viewer format only when no adapter recorded a request.
            if logged.attempts or messages is None:
                return
            try:
                payload = json.dumps(project_business_data(messages), ensure_ascii=False, indent=2, default=str)
                self._safe_write_chunk(
                    channel,
                    f"[REQUEST TO LLM]\nmax_tokens={max_tokens}\n{payload}\n\n[RESPONSE FROM LLM]\n",
                )
            except Exception as exc:
                _logger.warning("无法记录模型请求 (%s)", type(exc).__name__)

        args = (max_tokens,) if callback is None else (max_tokens, record_chunk)
        method = "chat" if callback is None else "chat_stream"
        try:
            prepared_call = getattr(self._delegate, method + "_prepared", None) if prepared else None
            if callable(prepared_call):
                if isinstance(request, PreparedLlmRequest):
                    wrapped = PreparedLlmRequest(request.prepare, lambda data: capture(request.finalize(data)))
                else:

                    def wrapped():
                        return capture(request())

                response = prepared_call(wrapped, *args)
            else:
                if prepared:
                    capture(_prepare_messages(request))
                response = getattr(self._delegate, method)(messages, *args)
        except BaseException as exc:
            write_fallback()
            raw_response = _safe_field(exc, "raw_response")
            if not logged.attempts:
                if isinstance(raw_response, str):
                    self._safe_write_chunk(channel, f"\n[INVALID RESPONSE FROM LLM]\n{raw_response}\n")
                elif chunks:
                    self._safe_write_chunk(channel, "".join(chunks))
                    chunks.clear()
                current_group().event(
                    "workflow_error",
                    stage="preparation" if messages is None else "client",
                    error=type(exc).__name__,
                )
            if isinstance(exc, Exception):
                self._write_error(channel, exc)
            else:
                self._safe_write_line(channel, "[CANCELLED]")
            raise
        write_fallback()
        if not logged.attempts:
            self._safe_write_line(channel, "".join(chunks) if chunks else response)
        if not response or not response.strip():
            self._safe_write_line(channel, "[EMPTY RESPONSE] Provider returned an empty successful response")
        return response

    def _write_error(self, channel: str, exc: Exception) -> None:
        try:
            details = _exception_details(exc, client_diagnostic_redactor(self._delegate))
            payload = json.dumps(details, ensure_ascii=False, indent=2, default=str)
        except Exception as projection_error:
            payload = json.dumps({
                "exception_type": type(exc).__name__,
                "projection_error": type(projection_error).__name__,
            })
        self._safe_write_chunk(channel, f"\n[ERROR]\n{payload}\n")

    def _write_budget_metrics(self, channel: str) -> None:
        metrics = getattr(self._delegate, "last_call_metrics", None)
        if metrics is None:
            return
        self._safe_write_line(
            channel,
            "[REQUEST BUDGET] "
            f"wait_ms={metrics.admission_wait_ms} "
            f"in_flight={metrics.in_flight_at_admission} "
            f"peak_in_flight={metrics.peak_in_flight} "
            f"preparation_wait_ms={getattr(metrics, 'preparation_wait_ms', 0)} "
            f"preparation_ms={getattr(metrics, 'preparation_ms', 0)} "
            "scope=logical_model_call",
        )

    def _safe_write_chunk(self, channel: str, content: str) -> None:
        try:
            self._store.write_chunk(channel, content if getattr(self._store, "group", None) else safe_text(content))
        except Exception as exc:
            _logger.warning("记录 LLM 调用日志失败，模型调用继续: %s", exc)

    def _safe_write_line(self, channel: str, content: str) -> None:
        try:
            self._store.write_line(channel, content if getattr(self._store, "group", None) else safe_text(content))
        except Exception as exc:
            _logger.warning("记录 LLM 调用错误日志失败，保留原始异常: %s", exc)


def _prepare_messages(request: Callable[[], list[dict]] | PreparedLlmRequest) -> list[dict]:
    if isinstance(request, PreparedLlmRequest):
        return request.finalize(request.prepare())
    return request()


def _exception_details(exc: Exception, redactor: SecretRedactor | None = None) -> dict[str, Any]:
    redactor = redactor or SecretRedactor.default()
    details: dict[str, Any] = {
        "exception_type": type(exc).__name__,
        "message": redactor.redact_text(diagnostic_exception_text(exc)),
    }
    for field in ("status_code", "status", "code", "body", "error", "request_id", "requestId", "validation_details"):
        value = _safe_field(exc, field)
        if value is not None:
            details[field] = project_business_data(value) if field == "validation_details" else redactor.redact(value)
    exception_request_ids = _request_id_headers(_safe_field(exc, "headers"), redactor)
    if exception_request_ids:
        details["request_ids"] = exception_request_ids

    response = _safe_field(exc, "response")
    if response is not None:
        response_details: dict[str, Any] = {}
        for field in ("status_code", "status", "code", "request_id", "requestId"):
            value = _safe_field(response, field)
            if value is not None:
                response_details[field] = redactor.redact(value)
        body = _safe_field(response, "body")
        if body is None:
            body = _safe_field(response, "text")
        if body is None:
            response_json = _safe_field(response, "json")
            if callable(response_json):
                try:
                    body = response_json()
                except Exception:
                    body = None
        if body is not None:
            response_details["body"] = redactor.redact(body)
        headers = _safe_field(response, "headers")
        request_ids = _request_id_headers(headers, redactor)
        if request_ids:
            response_details["request_ids"] = request_ids
        if response_details:
            details["response"] = response_details
    return details


def _safe_field(value: object, name: str) -> Any:
    if isinstance(value, Mapping):
        return value.get(name)
    try:
        return getattr(value, name, None)
    except Exception:
        return None


def _request_id_headers(headers: object, redactor: SecretRedactor) -> dict[str, str]:
    if not isinstance(headers, Mapping):
        return {}
    result: dict[str, str] = {}
    for key, value in headers.items():
        normalized = str(key).casefold().replace("_", "-")
        if normalized in {"request-id", "x-request-id", "x-amzn-requestid", "cf-ray"}:
            result[str(key)] = redactor.redact_text(str(value))
    return result


__all__ = ["WorkflowLoggingLLMClient"]
