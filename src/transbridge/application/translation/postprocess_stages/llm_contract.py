# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from transbridge.application.io import EntryKey

from ..postprocess_snapshot import PostProcessCandidate


class PostProcessLlmPhase(StrEnum):
    REFINE = "refine"
    POLISH = "polish"
    ARBITRATE = "arbitrate"


@dataclass(frozen=True, slots=True)
class PostProcessLlmRequest:
    phase: PostProcessLlmPhase
    run_id: str
    candidates: tuple[PostProcessCandidate, ...]
    target_locale: str = "zh_CN"
    game_profile: str = "skyrim_se"
    base_url: str = "http://127.0.0.1"
    model: str = "fixture-model"


@dataclass(frozen=True, slots=True)
class PostProcessLlmResponse:
    """Per-key result value; arbitrate responses carry the final verdict."""

    values: tuple[tuple[EntryKey, str], ...]
    response_sha256: str
    review_details: tuple[tuple[EntryKey, dict[str, str]], ...] = ()

    def __post_init__(self) -> None:
        keys = tuple(key for key, _ in self.values)
        if len(keys) != len(set(keys)):
            raise ValueError("post-process LLM response contains duplicate EntryKeys")
        if any(not isinstance(value, str) for _, value in self.values):
            raise ValueError("post-process LLM response values must be strings")
        if not _is_sha256(self.response_sha256):
            raise ValueError("post-process LLM response summary must be a SHA-256 digest")

    def by_key(self) -> dict[EntryKey, str]:
        return dict(self.values)


class PostProcessLlmError(RuntimeError):
    def __init__(self, code: str, safe_message: str, *, response_sha256: str | None = None) -> None:
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message
        self.response_sha256 = response_sha256


class PostProcessLlmPort(Protocol):
    def apply(self, phase: PostProcessLlmPhase, request: PostProcessLlmRequest) -> PostProcessLlmResponse: ...


def _is_sha256(value: str) -> bool:
    return len(value) == 64 and all(character in "0123456789abcdef" for character in value)
