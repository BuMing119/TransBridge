# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import hashlib
import json
from typing import Any
from urllib import error, request

from transbridge.ai_translator.structured_schemas import POSTPROCESS_VALUES_OUTPUT_SCHEMA
from transbridge.application.io import EntryKey
from transbridge.infra.llm_structured_outputs import (
    LlmStructuredOutputError,
    ensure_openai_responses_structured_output_completion,
    openai_responses_text_config,
    validate_structured_output,
)

from ..postprocess_review import response_reviews
from ..workload_models import canonical_hash
from .llm_contract import PostProcessLlmError, PostProcessLlmPhase, PostProcessLlmRequest, PostProcessLlmResponse
from .payload import request_payload, response_values


class OpenAiPostProcessHttpPort:
    """Transport-neutral controlled-LLM adapter for the post-process chain."""

    def __init__(
        self,
        *,
        credential: Any = None,
        timeout_seconds: float = 30.0,
        max_response_bytes: int = 4 * 1024 * 1024,
    ) -> None:
        if timeout_seconds <= 0 or max_response_bytes < 1024:
            raise ValueError("HTTP post-process timeout and response limit must be positive")
        self._credential = credential or (lambda: None)
        self._timeout = timeout_seconds
        self._max_response_bytes = max_response_bytes

    def apply(self, phase: PostProcessLlmPhase, req: PostProcessLlmRequest) -> PostProcessLlmResponse:
        payload = request_payload(phase, req)
        payload["input"] = payload.pop("messages")
        payload["text"] = openai_responses_text_config(POSTPROCESS_VALUES_OUTPUT_SCHEMA)
        payload["store"] = False
        body = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Idempotency-Key": canonical_hash({
                "phase": phase.value,
                "run_id": req.run_id,
                "keys": [key.to_dict() for key in _keys(req)],
            }),
        }
        credential = self._credential()
        if credential:
            headers["Authorization"] = f"Bearer {credential}"
        http_request = request.Request(_endpoint(req), data=body, headers=headers, method="POST")
        try:
            with request.urlopen(http_request, timeout=self._timeout) as response:
                raw = response.read(self._max_response_bytes + 1)
        except error.HTTPError as exc:
            raw = exc.read(self._max_response_bytes + 1)
            raise PostProcessLlmError(
                f"POSTPROCESS_HTTP_{exc.code}",
                "The post-process service rejected the request.",
                response_sha256=hashlib.sha256(raw).hexdigest(),
            ) from None
        except (error.URLError, TimeoutError):
            raise PostProcessLlmError(
                "POSTPROCESS_TRANSPORT_UNAVAILABLE",
                "The post-process service is unavailable.",
            ) from None
        if len(raw) > self._max_response_bytes:
            raise PostProcessLlmError(
                "POSTPROCESS_RESPONSE_TOO_LARGE",
                "The post-process response exceeded the configured size limit.",
                response_sha256=hashlib.sha256(raw).hexdigest(),
            )
        response_sha256 = hashlib.sha256(raw).hexdigest()
        try:
            payload = json.loads(raw.decode("utf-8"))
            content_text = validate_structured_output(_response_content(payload), POSTPROCESS_VALUES_OUTPUT_SCHEMA)
            content = json.loads(content_text)
            values = response_values(content)
            reviews = response_reviews(content)
        except (
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            UnicodeDecodeError,
            json.JSONDecodeError,
            LlmStructuredOutputError,
        ):
            raise PostProcessLlmError(
                "POSTPROCESS_RESPONSE_MALFORMED",
                "The post-process service returned malformed JSON.",
                response_sha256=response_sha256,
            ) from None
        return PostProcessLlmResponse(values, response_sha256, reviews)


def _keys(request: PostProcessLlmRequest) -> tuple[EntryKey, ...]:
    return tuple(candidate.entry_key for candidate in request.candidates)


def _endpoint(request: PostProcessLlmRequest) -> str:
    return request.base_url.rstrip("/") + "/responses"


def _response_content(payload: Any) -> str:
    if not isinstance(payload, dict):
        raise TypeError("response root must be an object")
    output = payload.get("output")
    if not isinstance(output, list):
        raise TypeError("response output must be an array")
    parts = [
        part
        for item in output
        if isinstance(item, dict) and item.get("type") == "message"
        for part in item.get("content", ())
        if isinstance(part, dict)
    ]
    refusal = next((part.get("refusal") or "refused" for part in parts if part.get("type") == "refusal"), None)
    ensure_openai_responses_structured_output_completion(
        status=payload.get("status"),
        incomplete_reason=(payload.get("incomplete_details") or {}).get("reason"),
        refusal=refusal,
    )
    text_parts = [part["text"] for part in parts if part.get("type") == "output_text"]
    return "".join(text_parts)
