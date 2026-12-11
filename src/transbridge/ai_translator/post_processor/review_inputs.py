# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Normalize review identifiers and construct the next stage's detached inputs."""

from __future__ import annotations

from dataclasses import replace

from transbridge.application.translation.entry_alias import ai_entry_id, ai_entry_key

from .base import PostProcessIssue


class ReviewInputs:
    """Resolve both local and serialized entry keys for one review."""

    def __init__(self, entries):
        self.entries = entries
        self._entry_id_by_alias = {
            alias: ai_entry_id(entry)
            for entry in entries
            for alias in {str(ai_entry_id(entry)), str(ai_entry_key(entry))}
        }

    def canonical_issue(self, issue: PostProcessIssue) -> PostProcessIssue:
        entry_id = self._entry_id_by_alias.get(str(issue.entry_id), str(issue.entry_id))
        return issue if issue.entry_id == entry_id else replace(issue, entry_id=entry_id)

    def canonical_results(self, values: dict) -> dict:
        return {self._entry_id_by_alias.get(str(key), str(key)): value for key, value in values.items()}

    def polish_candidates(self, scope, issues_by_entry, refine_results):
        entries = self.entries
        if scope == "passed":
            # 只润色无问题的条目
            return [e for e in entries if e.translation and ai_entry_id(e) not in issues_by_entry]
        if scope == "has_issues":
            # 只润色有问题的条目（修复后润色）
            return [
                e
                for e in entries
                if e.translation and ai_entry_id(e) in issues_by_entry and ai_entry_id(e) in refine_results
            ]
        return [e for e in entries if e.translation]


def refined_polish_inputs(entries_to_polish, refine_results):
    return [
        replace(
            entry,
            translation=refine_results[ai_entry_id(entry)].refined_translation,
        )
        if ai_entry_id(entry) in refine_results and refine_results[ai_entry_id(entry)].refined_translation
        else entry
        for entry in entries_to_polish
    ]


def partition_arbitration(contexts, quick_decide):
    """Keep rule decisions out of model requests, preserving input order."""
    needs_llm = []
    quick_decisions = {}
    for context in contexts:
        quick = quick_decide(context) if callable(quick_decide) else None
        if quick is None:
            needs_llm.append(context)
        else:
            quick_decisions[ai_entry_key(context.entry)] = quick
    return quick_decisions, needs_llm
