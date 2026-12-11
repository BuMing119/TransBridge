# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Classify already translated entries before any requests or cache writes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from transbridge.application.io.identity import EntryKey, SourceNamespace
from transbridge.converter.context_categories import AUTO_TERM_CONTEXTS
from transbridge.converter.translation_entry import STAGE_HIDDEN, STAGE_QUESTIONABLE

from .existing_term_selection import TermCandidate
from .term_formats import TermEntry
from .term_validation import valid_term_pair

if TYPE_CHECKING:
    from transbridge.converter.translation_entry import TranslationEntry

EXISTING_NAME_SOURCE = "existing_name"


@dataclass(frozen=True, slots=True)
class ExistingTextPair:
    entry_key: EntryKey
    original: str
    translation: str

    def as_payload(self) -> dict[str, str]:
        return {"original": self.original, "translation": self.translation}


def should_seed_existing_terms(
    entries: list[TranslationEntry],
    candidates: list[TranslationEntry],
) -> bool:
    """Return whether the current run is translating the unfinished part of an existing corpus."""

    has_existing_translation = any(eligible_existing_entry(entry) for entry in entries)
    has_untranslated_candidate = any(not entry.translation.strip() for entry in candidates)
    return has_existing_translation and has_untranslated_candidate


def eligible_existing_entry(entry: TranslationEntry) -> bool:
    return bool(
        entry.original.strip() and entry.translation.strip() and entry.stage not in {STAGE_HIDDEN, STAGE_QUESTIONABLE}
    )


def _entry_identity(entry: TranslationEntry) -> EntryKey:
    identity = getattr(entry, "identity", None)
    if isinstance(identity, EntryKey):
        return identity
    return EntryKey(SourceNamespace.legacy(), str(entry.key))


def direct_terms_from_names(entries: list[TranslationEntry]) -> list[TermCandidate]:
    terms: list[TermCandidate] = []
    for entry in entries:
        context = entry.context or ""
        context_base = context.split("|", 1)[0]
        if context_base not in AUTO_TERM_CONTEXTS or not valid_term_pair(entry.original, entry.translation):
            continue
        terms.append(
            TermCandidate(
                entry=TermEntry(
                    term=entry.original.strip(),
                    translation=entry.translation.strip(),
                    source=EXISTING_NAME_SOURCE,
                    context=context,
                ),
                entry_keys=(_entry_identity(entry),),
            )
        )
    return terms


def existing_text_pairs(entries: list[TranslationEntry]) -> list[ExistingTextPair]:
    return [
        ExistingTextPair(
            entry_key=_entry_identity(entry),
            original=entry.original,
            translation=entry.translation,
        )
        for entry in entries
        if (entry.context or "").split("|", 1)[0] not in AUTO_TERM_CONTEXTS
    ]
