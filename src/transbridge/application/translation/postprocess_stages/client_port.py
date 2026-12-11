# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import hashlib
import json
from typing import Any

from transbridge.ai_translator.structured_schemas import POSTPROCESS_VALUES_OUTPUT_SCHEMA
from transbridge.infra.llm_structured_outputs import attach_structured_output_directive

from ..postprocess_review import response_reviews
from .llm_contract import PostProcessLlmError, PostProcessLlmPhase, PostProcessLlmRequest, PostProcessLlmResponse
from .payload import request_payload, response_values


class LlmClientPostProcessPort:
    """Run post-process requests through the configured, run-limited LLM client."""

    def __init__(self, client: Any, *, max_output_tokens: int = 4000) -> None:
        self._client = client
        self._max_output_tokens = max_output_tokens

    def apply(self, phase: PostProcessLlmPhase, req: PostProcessLlmRequest) -> PostProcessLlmResponse:
        messages = request_payload(phase, req)["messages"]
        messages[-1] = attach_structured_output_directive(messages[-1], POSTPROCESS_VALUES_OUTPUT_SCHEMA)
        try:
            content = self._client.chat(messages, max_tokens=self._max_output_tokens)
        except Exception as exc:
            raise PostProcessLlmError(
                "POSTPROCESS_LLM_CALL_FAILED",
                f"The post-process model call failed: {type(exc).__name__}",
            ) from exc
        encoded = str(content).encode("utf-8")
        response_sha256 = hashlib.sha256(encoded).hexdigest()
        try:
            payload = json.loads(content)
            values = response_values(payload)
            reviews = response_reviews(payload)
        except (TypeError, ValueError, json.JSONDecodeError):
            raise PostProcessLlmError(
                "POSTPROCESS_RESPONSE_MALFORMED",
                "The post-process model returned malformed JSON.",
                response_sha256=response_sha256,
            ) from None
        return PostProcessLlmResponse(values, response_sha256, reviews)
