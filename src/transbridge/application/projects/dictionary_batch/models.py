# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Immutable inputs and per-file outcomes for the personal dictionary."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Self

from transbridge.application.contracts import RequestContext
from transbridge.config.text_encoding import TextEncodings
from transbridge.translation_memory.library import DictionaryLibrary

from ..dictionary_apply import dictionary_library
from ..source_encoding import context_text_encodings


@dataclass(frozen=True, slots=True)
class BatchTarget:
    """Capture the game, locale, read settings and library before dispatch to a worker."""

    library: DictionaryLibrary
    encodings: TextEncodings
    request: RequestContext

    @classmethod
    def from_context(cls, context) -> Self:
        encodings = context_text_encodings(context)
        return cls(
            dictionary_library(context, encodings=encodings, variant_identity=None),
            encodings,
            getattr(context, "runtime_context", None) or RequestContext("ui.dictionary.batch"),
        )

    @property
    def game(self) -> str:
        return self.library.game

    @property
    def source_locale(self) -> str:
        return self.library.source_locale

    @property
    def target_locale(self) -> str:
        return self.library.target_locale


@dataclass(frozen=True, slots=True)
class BatchPair:
    translation: Path
    plugin: Path | None = None
    format_label: str = ""
    note: str = ""
    blocked: bool = False
    suggested_name: str = ""
    candidates: tuple[Path, ...] = ()
    issue: Literal["missing", "ambiguous", "conflict", "unreadable", "unsupported"] | None = None


@dataclass(frozen=True, slots=True)
class ScanResult:
    plugins: tuple[Path, ...]
    pairs: tuple[BatchPair, ...]
    issues: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class BatchResult:
    pair: BatchPair
    status: Literal["success", "skipped", "failed", "cancelled", "pending"]
    note: str = ""
    total: int = 0
    matched: int = 0
    eligible: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    protected: int = 0
    duplicates: int = 0

    @property
    def changed(self) -> bool:
        return self.inserted + self.updated > 0
