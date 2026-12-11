"""Verify stage boundaries without a model client, checkpoint store or UI."""

from types import SimpleNamespace

from transbridge.ai_translator.existing_term_inputs import direct_terms_from_names, existing_text_pairs
from transbridge.ai_translator.post_processor.base import PostProcessIssue
from transbridge.ai_translator.post_processor.review_inputs import (
    ReviewInputs,
    partition_arbitration,
    refined_polish_inputs,
)
from transbridge.ai_translator.translator.run_inputs import committed_review_entries, translation_input
from transbridge.converter.translation_entry import TranslationEntry


def _entry(key, context="INFO:NAM1"):
    return TranslationEntry(f"id-{key}", key, "Dragon", "龙", 2, context)


def test_seed_inputs_preserve_source_identity_and_exclude_name_records_from_model_input():
    name = _entry("name", "NPC_:FULL|quest")
    dialogue = _entry("line")
    entries = [name, dialogue]
    assert [term.entry_keys for term in direct_terms_from_names(entries)] == [(name.identity,)]
    assert [pair.entry_key for pair in existing_text_pairs(entries)] == [dialogue.identity]


def test_review_intersects_run_scope_with_committed_and_reused_keys_in_collection_order():
    applied, reused, outside, rejected = map(_entry, ("applied", "reused", "outside", "rejected"))
    inputs = [translation_input(entry, None) for entry in (applied, rejected)]
    entries = [outside, reused, rejected, applied]
    commit = SimpleNamespace(
        value={
            "applied_keys": [applied.identity.to_dict(), outside.identity.to_dict()],
            "already_committed_keys": [reused.identity.to_dict()],
        }
    )
    assert committed_review_entries(entries, inputs, [[reused.key]], commit) == [reused, applied]
    assert committed_review_entries(entries, inputs, [[reused.key]], None) == []


def test_review_aliases_and_refinement_do_not_mutate_the_preview_input():
    first, second = _entry("one"), _entry("two")
    review = ReviewInputs([first, second])
    issue = PostProcessIssue(first.key, "term_mismatch", "error", "conflict", "Dragon", "龙")
    fixes = review.canonical_results({first.key: SimpleNamespace(refined_translation="巨龙")})
    assert review.canonical_issue(issue).entry_id == first.id
    assert issue.entry_id == first.key
    selected = review.polish_candidates("has_issues", {first.id: [issue]}, fixes)
    assert [row.translation for row in refined_polish_inputs(selected, fixes)] == ["巨龙"]
    assert first.translation == "龙"
    contexts = [SimpleNamespace(entry=entry) for entry in (first, second)]
    quick, model = partition_arbitration(contexts, lambda row: "pass" if row.entry is second else None)
    assert review.canonical_results(quick) == {second.id: "pass"}
    assert model == contexts[:1]
