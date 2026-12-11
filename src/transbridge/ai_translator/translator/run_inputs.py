# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Entry eligibility and input snapshots at the boundaries of a translation run."""

from __future__ import annotations

from typing import TYPE_CHECKING

from transbridge.application.io.stage_policy import DEFAULT_STAGE_POLICY
from transbridge.application.translation.entry_alias import ai_entry_key
from transbridge.application.translation.workload_models import TranslationInput

from ..translation_entry_outcomes import committed_entry_keys

if TYPE_CHECKING:
    from transbridge.ai_translator.term_database import TermDatabaseManager
    from transbridge.converter.translation_entry import TranslationEntry


def select_stage_candidates(candidates: list, *, overwrite: bool) -> list:
    """Apply workflow targeting first, then the shared discrete Stage policy."""
    selected = candidates
    if not overwrite:
        selected = [entry for entry in selected if not entry.translation or entry.stage == 0]
    return [
        entry
        for entry in selected
        if entry.original.strip()
        and DEFAULT_STAGE_POLICY.allows_ai(entry.stage, entry.translation, original=entry.original)
    ]


def select_post_process_candidates(entries: list, target_entry_ids: list[str] | None) -> list:
    """Keep post-processing inside the same automatic-edit policy as translation."""
    target_set = None if target_entry_ids is None else set(target_entry_ids)
    return [
        entry
        for entry in entries
        if entry.original.strip()
        and entry.translation
        and (target_set is None or ai_entry_key(entry) in target_set)
        and DEFAULT_STAGE_POLICY.allows_ai(entry.stage, entry.translation, original=entry.original)
    ]


def committed_review_entries(collection, translation_inputs, completed_batches, commit):
    """Only entries in this run and accepted by the collection may enter review."""
    report_scope_ids = {
        entry.entry_key.serialize() if entry.entry_key.original is not None else entry.entry_key.local_key
        for entry in translation_inputs
    }
    for completed_batch in completed_batches:
        report_scope_ids.update(completed_batch)
    report_entries = select_post_process_candidates(list(collection), sorted(report_scope_ids))
    committed_keys = committed_entry_keys(commit)
    return [entry for entry in report_entries if entry.identity in committed_keys]


def translation_input(entry: TranslationEntry, term_manager: TermDatabaseManager | None) -> TranslationInput:
    return TranslationInput(
        entry.identity,
        entry.revision,
        entry.original,
        entry.translation,
        entry.stage,
        entry.context or "",
        _terminology_plugin_id(term_manager, entry),
    )


def _terminology_plugin_id(term_manager: object | None, entry: object) -> str | None:
    if term_manager is None:
        return None
    uses_project_context = getattr(term_manager, "uses_project_context", None)
    if callable(uses_project_context) and not uses_project_context():
        return None
    lookup = getattr(term_manager, "lookup_context_for_entry", None)
    if not callable(lookup):
        return None
    context = lookup(entry)
    plugin_id = None if context is None else getattr(context, "plugin_id", None)
    return plugin_id if isinstance(plugin_id, str) and plugin_id.strip() else None
