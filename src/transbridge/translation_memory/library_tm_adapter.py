# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""FOMOD translation-memory query adapter backed by Schema v4 SQLite DictionaryLibrary."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from transbridge.application.io import EntryKey, StageOperation, StagePolicy
from transbridge.converter.translation_entry import TranslationEntry

from .contracts import (
    TmMatchStatus,
    TranslationMemoryCandidate,
    TranslationMemoryQuery,
    TranslationMemoryQueryResult,
)
from .library import DictionaryLibrary
from .library_matching import LibraryMatcher

_LANGUAGE_CODES = {
    "english": "en",
    "chinese": "zh",
    "french": "fr",
    "german": "de",
    "italian": "it",
    "spanish": "es",
    "portuguese": "pt",
    "danish": "da",
    "finnish": "fi",
    "norwegian": "no",
    "swedish": "sv",
    "polish": "pl",
    "czech": "cs",
    "hungarian": "hu",
    "russian": "ru",
    "greek": "el",
    "turkish": "tr",
    "arabic": "ar",
    "japanese": "ja",
    "korean": "ko",
    "thai": "th",
}


def normalize_library_locale(value: str) -> str:
    """Normalize a language label or locale tag (e.g. 'en_US', 'zh_CN', 'chinese') to a library partition code."""
    token = value.strip().casefold()
    if not token:
        raise ValueError("locale must not be empty")
    if token in _LANGUAGE_CODES:
        return _LANGUAGE_CODES[token]
    primary = token.replace("-", "_").split("_", 1)[0]
    if not primary:
        raise ValueError(f"unsupported locale: {value!r}")
    return _LANGUAGE_CODES.get(primary, primary)


@dataclass(frozen=True, slots=True)
class LibrarySnapshot:
    """One indexed partition for all plugins in a single FOMOD run."""

    source_locale: str
    target_locale: str
    active_main: str
    matcher: LibraryMatcher

    @classmethod
    def load(cls, library: DictionaryLibrary) -> LibrarySnapshot:
        personal, main, active_main = library.active_records()
        matcher = LibraryMatcher(index_text=False)
        for records, is_main in ((personal, False), (main, True)):
            for record in records:
                if record.entry_stage in {1, 3, 5} and record.translation:
                    matcher.add(record, main=is_main)
        return cls(library.source_locale, library.target_locale, active_main, matcher)


class LibraryTranslationMemoryService:
    """Read-only FOMOD query adapter reading Schema v4 SQLite libraries using exact-record matching only."""

    def __init__(
        self,
        library: DictionaryLibrary | LibrarySnapshot,
        *,
        entries_by_key: Mapping[EntryKey, TranslationEntry],
        mod_file_id: str,
        stage_policy: StagePolicy | None = None,
    ) -> None:
        self._library = library if isinstance(library, LibrarySnapshot) else LibrarySnapshot.load(library)
        self._entries_by_key = dict(entries_by_key)
        self._mod_file_id = mod_file_id
        self._stage_policy = stage_policy or StagePolicy()

    def query(
        self,
        request: TranslationMemoryQuery,
        cancellation: object | None = None,
    ) -> TranslationMemoryQueryResult:
        if _cancelled(cancellation):
            return TranslationMemoryQueryResult(cancelled=True)
        stage = self._stage_policy.evaluate(
            request.stage,
            "",
            StageOperation.TM_READ,
            original=request.original,
        )
        if stage.blocks_publish:
            diagnostics = (stage.diagnostic,) if stage.diagnostic is not None else ()
            return TranslationMemoryQueryResult(diagnostics=diagnostics, blocks_publish=True)
        if not stage.include_tm:
            return TranslationMemoryQueryResult()

        if (
            normalize_library_locale(request.source_locale) != self._library.source_locale
            or normalize_library_locale(request.target_locale) != self._library.target_locale
        ):
            return TranslationMemoryQueryResult()

        entry = self._entries_by_key.get(request.entry_key)
        if entry is None:
            return TranslationMemoryQueryResult()

        winner = self._library.matcher.lookup_exact(entry, self._mod_file_id)
        if winner is None:
            return TranslationMemoryQueryResult()

        if winner.main:
            dictionary_id = f"main:{self._library.active_main}"
            scope = "global"
        else:
            dictionary_id = "personal"
            scope = "project"
        candidate = TranslationMemoryCandidate(
            entry_key=request.entry_key,
            translation=winner.translation,
            dictionary_id=dictionary_id,
            dictionary_revision=1,
            dictionary_scope=scope,
            match_status=TmMatchStatus.EXACT,
            matched_via="key",
            reasons=("matched_by_sqlite_exact",),
            provenance=(),
        )
        return TranslationMemoryQueryResult(candidates=(candidate,), selected=candidate)


def _cancelled(signal: object | None) -> bool:
    if signal is None:
        return False
    state = getattr(signal, "is_cancelled", None)
    if state is not None:
        return bool(state() if callable(state) else state)
    is_set = getattr(signal, "is_set", None)
    return bool(is_set()) if callable(is_set) else False


__all__ = ["LibrarySnapshot", "LibraryTranslationMemoryService", "normalize_library_locale"]
