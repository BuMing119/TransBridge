# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Choose consistent terminology from existing translations and retain rejection evidence."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import re
from typing import Literal
import unicodedata

from transbridge.application.io.identity import EntryKey

from .term_formats import TermEntry

_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class TermConflictEvidence:
    """One immutable entry-level explanation of a rejected terminology candidate."""

    entry_key: EntryKey
    term: str
    observed_translation: str
    canonical_translation: str
    kind: Literal["candidate_internal", "effective_library"]
    candidate_source: str = ""
    candidate_context: str = ""
    canonical_source: str = ""
    canonical_context: str = ""


@dataclass(frozen=True, slots=True)
class TermCandidate:
    entry: TermEntry
    entry_keys: tuple[EntryKey, ...]


@dataclass(frozen=True, slots=True)
class ExistingTermSelection:
    accepted: list[TermCandidate]
    conflicts: int
    skipped_existing: int
    conflict_records: tuple[TermConflictEvidence, ...]


def select_existing_terms(
    candidates: list[TermCandidate],
    *,
    resolve: Callable[[str], TermEntry | None] | None,
    has_term: Callable[[str], bool],
) -> ExistingTermSelection:
    merged, conflicts, conflict_records = _merge_without_conflicts(candidates)
    accepted: list[TermCandidate] = []
    skipped_existing = 0
    for candidate in merged:
        term = candidate.entry
        canonical = resolve(term.term) if callable(resolve) else None
        if canonical is not None and not isinstance(canonical, TermEntry):
            raise TypeError("resolve_term() must return TermEntry or None")
        if canonical is not None:
            if _normalized_translation(canonical.translation) == _normalized_translation(term.translation):
                skipped_existing += 1
                continue
            conflicts += 1
            conflict_records.extend(
                _library_conflict_records(
                    candidate,
                    canonical,
                )
            )
            continue
        # Some external term libraries only expose a membership query.
        if has_term(term.term):
            skipped_existing += 1
            continue
        accepted.append(candidate)

    return ExistingTermSelection(accepted, conflicts, skipped_existing, tuple(conflict_records))


def _normalized_source(value: str) -> str:
    return _WHITESPACE_RE.sub(" ", unicodedata.normalize("NFKC", value)).strip().casefold()


def _normalized_translation(value: str) -> str:
    return _WHITESPACE_RE.sub(" ", unicodedata.normalize("NFKC", value)).strip()


def _merge_without_conflicts(
    candidates: list[TermCandidate],
) -> tuple[list[TermCandidate], int, list[TermConflictEvidence]]:
    grouped: dict[str, dict[str, TermCandidate]] = {}
    for candidate in candidates:
        entry = candidate.entry
        term = entry.term.strip()
        translation = entry.translation.strip()
        if not term or not translation:
            continue
        source_key = _normalized_source(term)
        target_key = _normalized_translation(translation)
        translations = grouped.setdefault(source_key, {})
        existing = translations.get(target_key)
        if existing is None:
            translations[target_key] = candidate
        else:
            translations[target_key] = TermCandidate(
                entry=existing.entry,
                entry_keys=_unique_keys((*existing.entry_keys, *candidate.entry_keys)),
            )

    merged: list[TermCandidate] = []
    conflicts = 0
    records: list[TermConflictEvidence] = []
    for translations in grouped.values():
        if len(translations) != 1:
            conflicts += 1
            records.extend(_internal_conflict_records(tuple(translations.values())))
            continue
        merged.append(next(iter(translations.values())))
    return merged, conflicts, records


def _internal_conflict_records(candidates: tuple[TermCandidate, ...]) -> list[TermConflictEvidence]:
    records: list[TermConflictEvidence] = []
    reference = candidates[0]
    alternative = candidates[1]
    for candidate in candidates:
        canonical = alternative if candidate is reference else reference
        records.extend(
            TermConflictEvidence(
                entry_key=entry_key,
                term=candidate.entry.term,
                observed_translation=candidate.entry.translation,
                canonical_translation=canonical.entry.translation,
                kind="candidate_internal",
                candidate_source=candidate.entry.source,
                candidate_context=candidate.entry.context,
                canonical_source=canonical.entry.source,
                canonical_context=canonical.entry.context,
            )
            for entry_key in candidate.entry_keys
        )
    return records


def _library_conflict_records(candidate: TermCandidate, canonical: TermEntry) -> list[TermConflictEvidence]:
    return [
        TermConflictEvidence(
            entry_key=entry_key,
            term=candidate.entry.term,
            observed_translation=candidate.entry.translation,
            canonical_translation=canonical.translation,
            kind="effective_library",
            candidate_source=candidate.entry.source,
            candidate_context=candidate.entry.context,
            canonical_source=canonical.source,
            canonical_context=canonical.context,
        )
        for entry_key in candidate.entry_keys
    ]


def _unique_keys(keys: tuple[EntryKey, ...]) -> tuple[EntryKey, ...]:
    return tuple(dict.fromkeys(keys))
