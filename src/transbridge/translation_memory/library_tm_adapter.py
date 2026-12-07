# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""FOMOD translation-memory query adapter backed by Schema v4 SQLite DictionaryLibrary."""

from __future__ import annotations

from collections.abc import Mapping

from transbridge.application.io import EntryKey, StageOperation, StagePolicy
from transbridge.converter.translation_entry import TranslationEntry, _normalize_text

from .contracts import (
    TmMatchStatus,
    TranslationMemoryCandidate,
    TranslationMemoryQuery,
    TranslationMemoryQueryResult,
)
from .library import DictionaryLibrary
from .library_matching import LibraryRecord, _Candidate, _ExactIndex, _local_locator, _plugin_name, locate_entry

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


class LibraryTranslationMemoryService:
    """Read-only FOMOD query adapter reading Schema v4 SQLite libraries using exact-record matching only."""

    def __init__(
        self,
        library: DictionaryLibrary,
        *,
        entries_by_key: Mapping[EntryKey, TranslationEntry],
        mod_file_id: str,
        stage_policy: StagePolicy | None = None,
    ) -> None:
        self._library = library
        self._entries_by_key = dict(entries_by_key)
        self._mod_file_id = mod_file_id
        self._stage_policy = stage_policy or StagePolicy()
        # Propagates DictionaryLibraryError immediately if the SQLite DB is legacy v1-v3 or unreadable.
        personal, main, active_main = library.active_records()
        self._active_main = active_main
        self._exact = _ExactIndex()
        self._raw = _ExactIndex()
        self._index_records(personal, is_main=False)
        self._index_records(main, is_main=True)

    def _index_records(self, records: list[LibraryRecord], *, is_main: bool) -> None:
        order = 0 if not is_main else 1_000_000_000
        for offset, record in enumerate(records):
            if record.entry_stage not in {1, 3, 5} or not record.translation:
                continue
            candidate = _Candidate(record.translation, _plugin_name(record.source_mod), is_main, order + offset)
            self._raw.add(record.locator, record.original, candidate)
            if not record.qualifier:
                self._exact.add(record.locator, _normalize_text(record.original), candidate)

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

        winner = self._match_exact(entry)
        if winner is None:
            return TranslationMemoryQueryResult()

        if winner.main:
            dictionary_id = f"main:{self._active_main}"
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

    def _match_exact(self, entry: TranslationEntry) -> _Candidate | None:
        location = locate_entry(entry, self._mod_file_id)
        source, owner = _plugin_name(self._mod_file_id), _plugin_name(location.owner)
        raw = self._raw.candidates(location.locator, entry.original, source, owner)
        if entry.requires_original_match:
            return _best_exact(source, owner, *raw)
        normalized = _normalize_text(entry.original)
        if not normalized:
            return None
        exact = self._exact.candidates(location.locator, normalized, source, owner)
        local = (
            self._exact.candidates(_local_locator(self._mod_file_id, entry.key), normalized, source, owner)
            if location.owner
            else ()
        )
        return _best_exact(source, owner, *raw, *exact, *local)


def _best_exact(source: str, owner: str, *candidates: _Candidate | None) -> _Candidate | None:
    return min(
        (item for item in candidates if item is not None),
        key=lambda item: (item.main, item.source != source, item.source != owner, item.order),
        default=None,
    )


def _cancelled(signal: object | None) -> bool:
    if signal is None:
        return False
    state = getattr(signal, "is_cancelled", None)
    if state is not None:
        return bool(state() if callable(state) else state)
    is_set = getattr(signal, "is_set", None)
    return bool(is_set()) if callable(is_set) else False


__all__ = ["LibraryTranslationMemoryService", "normalize_library_locale"]
