# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Isolate AI edits in a working copy and accept only unresolved plugin entries."""

from dataclasses import replace

from transbridge.application.fomod import CandidateOrigin, FomodCandidateSet, FomodTranslationCandidate
from transbridge.application.io import Provenance
from transbridge.converter.translation_entry_collection import TranslationEntryCollection


def prepare_ai_draft(entries, planned: FomodCandidateSet) -> TranslationEntryCollection:
    selected_by_key = {item.entry_key: item for item in planned.selected}
    working_entries = tuple(
        replace(
            entry,
            translation=selected_by_key[entry.identity].translation,
            stage=selected_by_key[entry.identity].resulting_stage,
        )
        if entry.identity in selected_by_key
        else replace(entry)
        for entry in entries
    )
    return TranslationEntryCollection(working_entries)


def accept_ai_translations(
    planned: FomodCandidateSet, source: TranslationEntryCollection, translated_entries: TranslationEntryCollection
) -> FomodCandidateSet:
    ai_candidates: list[FomodTranslationCandidate] = []
    for key in planned.unresolved:
        translated = translated_entries.get(key)
        original = source.get(key)
        if translated is None or original is None or not translated.translation:
            continue
        ai_candidates.append(
            FomodTranslationCandidate(
                key,
                original.revision,
                translated.translation,
                translated.stage,
                CandidateOrigin.AI,
                (Provenance(planned.run_id, "fomod-ai", "ai-fallback"),),
                ("migration_and_tm_unresolved",),
            )
        )

    resolved_ai = {item.entry_key for item in ai_candidates}
    return FomodCandidateSet(
        planned.run_id,
        (*planned.selected, *ai_candidates),
        planned.conflicts,
        tuple(key for key in planned.unresolved if key not in resolved_ai),
        planned.blockers,
        planned.diagnostics,
    )
