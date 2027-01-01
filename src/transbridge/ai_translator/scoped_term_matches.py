# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Batch semantic lookups within a scope while retaining entry-local references."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from transbridge.application.translation.entry_alias import ai_entry_key

from .literal_term_recall import LiteralTermRecall
from .related_terms import RELATED_TERM_LIMIT, select_related_terms
from .term_validation import valid_term_pair

if TYPE_CHECKING:
    from transbridge.converter.translation_entry import TranslationEntry

    from .term_semantic_retriever import TermSemanticRetriever


@dataclass
class ScopedTermMatches:
    """Keep literal terms and ranked semantic references separate for each entry."""

    flat_terms: dict[str, str]
    terms_by_entry: dict[str, dict[str, str]]
    related_terms_by_entry: dict[str, dict[str, str]] = field(default_factory=dict)


def match_contextual_terms(
    entries: list[TranslationEntry],
    *,
    context_for,
    literal,
    semantic: TermSemanticRetriever | None,
    max_terms: int,
    in_flight_terms: dict[str, str] | None,
) -> ScopedTermMatches:
    grouped = {}
    scoped = []
    for entry in entries:
        context = context_for(entry)
        matched = literal([entry.original], context=context)
        if in_flight_terms:
            recall = LiteralTermRecall((entry.original,))
            for term, translation in in_flight_terms.items():
                if valid_term_pair(term, translation) and recall.matches(term, case_sensitive=False):
                    matched.setdefault(term, translation)
        scoped.append((ai_entry_key(entry), context, entry.original, matched))
        if semantic is not None and entry.original.strip():
            grouped.setdefault(context, []).append(entry.original)

    candidates = {}
    if semantic is not None:
        for context, originals in grouped.items():
            candidates[context] = semantic.match_by_original(originals, RELATED_TERM_LIMIT, context=context)

    # Apply the global limit in original entry order, independent of query grouping.
    result = ScopedTermMatches({}, {})
    for key, context, original, matched in scoped:
        result.terms_by_entry[key] = matched
        result.flat_terms.update(matched)
        if semantic is not None:
            related = select_related_terms(matched, candidates.get(context, {}).get(original, {}))
            result.related_terms_by_entry[key] = related
            result.flat_terms.update(related)
    if len(result.flat_terms) > max_terms:
        selected = sorted(result.flat_terms, key=lambda term: (len(term), term.casefold()))[:max_terms]
        result.flat_terms = {term: result.flat_terms[term] for term in selected}
        for mapping in (result.terms_by_entry, result.related_terms_by_entry):
            for key, terms in mapping.items():
                mapping[key] = {term: value for term, value in terms.items() if term in result.flat_terms}
    return result
