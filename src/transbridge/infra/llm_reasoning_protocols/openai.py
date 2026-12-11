# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging

from transbridge.infra.llm_reasoning import (
    ReasoningCapability,
    ReasoningIntent,
    ReasoningRequestPatch,
)

from .probe_response import PROBE_MESSAGES, UNKNOWN_FIELD_WORDS, VALIDATION_WORDS, exception_text, response_field

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _OpenAIControlCandidate:
    mechanism: str
    field_names: tuple[str, ...]
    invalid_standard: dict[str, object]
    invalid_extra: dict[str, object]
    direct_standard: dict[str, object]
    direct_extra: dict[str, object]
    low_standard: dict[str, object]
    low_extra: dict[str, object]


_OPENAI_CANDIDATES = (
    _OpenAIControlCandidate(
        "reasoning_effort",
        ("reasoning_effort", "reasoning effort"),
        {"reasoning_effort": "__transbridge_probe__"},
        {},
        {"reasoning_effort": "none"},
        {},
        {"reasoning_effort": "low"},
        {},
    ),
    _OpenAIControlCandidate(
        "thinking_disabled",
        ("thinking",),
        {},
        {"thinking": {"type": "__transbridge_probe__"}},
        {},
        {"thinking": {"type": "disabled"}},
        {},
        {},
    ),
    _OpenAIControlCandidate(
        "enable_thinking",
        ("enable_thinking", "enable thinking"),
        {},
        {"enable_thinking": {"invalid": True}},
        {},
        {"enable_thinking": False},
        {},
        {},
    ),
)


class OpenAIReasoningProtocolMixin:
    """Reasoning extension implemented by an OpenAI-compatible client."""

    def detect_reasoning_capability(self):
        with self._lock:
            client = self._client
            self._active_requests += 1
        try:
            return detect_openai_reasoning_capability(client.chat.completions.create, model=self._model)
        finally:
            with self._lock:
                self._active_requests -= 1

    @staticmethod
    def build_reasoning_patch(capability, intent):
        return openai_reasoning_patch(capability, intent)

    @staticmethod
    def is_reasoning_control_rejection(exc: Exception, reasoning_patch) -> bool:
        return is_openai_reasoning_rejection(exc, reasoning_patch.mechanism)

    def chat_with_reasoning(self, messages: list[dict], max_tokens: int, reasoning_patch) -> str:
        return self._chat(messages, max_tokens, reasoning_patch=reasoning_patch)

    def chat_stream_with_reasoning(self, messages: list[dict], max_tokens: int, chunk_callback, reasoning_patch) -> str:
        return self._chat_stream(messages, max_tokens, chunk_callback, reasoning_patch=reasoning_patch)


def detect_openai_reasoning_capability(
    create: Callable[..., object],
    *,
    model: str,
) -> ReasoningCapability:
    """Use invalid-value handshakes so silently ignored fields never become supported."""

    recognized_but_unavailable = False
    direct_mechanism = ""
    low_mechanism = ""
    for candidate in _OPENAI_CANDIDATES:
        try:
            create(
                model=model,
                messages=PROBE_MESSAGES,
                max_tokens=8,
                **candidate.invalid_standard,
                **({"extra_body": candidate.invalid_extra} if candidate.invalid_extra else {}),
            )
        except Exception as exc:
            classification = _classify_probe_error(exc, candidate.field_names)
            if classification == "unrelated":
                return ReasoningCapability.indeterminate()
            if classification == "unknown":
                continue
            if classification != "validated":
                continue
        else:
            # A successful request with a deliberately invalid value means a
            # permissive gateway may have dropped the field.
            continue

        recognized_but_unavailable = True
        try:
            response = create(
                model=model,
                messages=PROBE_MESSAGES,
                max_tokens=8,
                **candidate.direct_standard,
                **({"extra_body": candidate.direct_extra} if candidate.direct_extra else {}),
            )
        except Exception as exc:
            classification = _classify_probe_error(exc, candidate.field_names)
            if classification == "unrelated":
                return ReasoningCapability.indeterminate()
        else:
            if not _has_reasoning_evidence(response):
                direct_mechanism = candidate.mechanism

        if candidate.low_standard or candidate.low_extra:
            try:
                create(
                    model=model,
                    messages=PROBE_MESSAGES,
                    max_tokens=8,
                    **candidate.low_standard,
                    **({"extra_body": candidate.low_extra} if candidate.low_extra else {}),
                )
            except Exception as exc:
                classification = _classify_probe_error(exc, candidate.field_names)
                if classification == "unrelated":
                    return ReasoningCapability.indeterminate()
            else:
                low_mechanism = candidate.mechanism

        if direct_mechanism:
            return ReasoningCapability.supported_controls(direct=direct_mechanism, low=low_mechanism)

    if direct_mechanism or low_mechanism:
        return ReasoningCapability.supported_controls(direct=direct_mechanism, low=low_mechanism)
    if recognized_but_unavailable:
        return ReasoningCapability.unsupported()
    return ReasoningCapability.indeterminate()


def openai_reasoning_patch(
    capability: ReasoningCapability,
    intent: ReasoningIntent,
) -> ReasoningRequestPatch | None:
    mechanism = capability.direct_mechanism
    if intent is ReasoningIntent.PREFER_LOW:
        mechanism = capability.low_mechanism or capability.direct_mechanism
    candidate = next((value for value in _OPENAI_CANDIDATES if value.mechanism == mechanism), None)
    if candidate is None:
        return None
    if intent is ReasoningIntent.PREFER_LOW:
        if capability.low_mechanism:
            return ReasoningRequestPatch(mechanism, dict(candidate.low_standard), dict(candidate.low_extra))
        return ReasoningRequestPatch(mechanism, dict(candidate.direct_standard), dict(candidate.direct_extra))
    if intent is ReasoningIntent.PREFER_DIRECT:
        return ReasoningRequestPatch(mechanism, dict(candidate.direct_standard), dict(candidate.direct_extra))
    return None


def is_openai_reasoning_rejection(exc: Exception, mechanism: str) -> bool:
    status = getattr(exc, "status_code", None)
    if status not in (400, 422):
        return False
    candidate = next((value for value in _OPENAI_CANDIDATES if value.mechanism == mechanism), None)
    if candidate is None:
        return False
    text = exception_text(exc)
    return any(field in text for field in candidate.field_names)


def _classify_probe_error(exc: Exception, fields: tuple[str, ...]) -> str:
    status = getattr(exc, "status_code", None)
    if status not in (400, 422):
        return "unrelated"
    text = exception_text(exc)
    if not any(field in text for field in fields):
        return "unrelated"
    if any(word in text for word in UNKNOWN_FIELD_WORDS):
        return "unknown"
    if any(word in text for word in VALIDATION_WORDS) or "__transbridge_probe__" in text:
        return "validated"
    return "ambiguous"


def _has_reasoning_evidence(response: object) -> bool:
    choices = response_field(response, "choices") or ()
    first = choices[0] if choices else None
    message = response_field(first, "message")
    if response_field(message, "reasoning_content") or response_field(message, "reasoning"):
        return True
    usage = response_field(response, "usage")
    details = response_field(usage, "completion_tokens_details")
    try:
        return int(response_field(details, "reasoning_tokens") or 0) > 0
    except (TypeError, ValueError):
        return False
