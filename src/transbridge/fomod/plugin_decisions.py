# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Translate only outstanding rows, preserve successes and stage confirmed plugin edits."""

from __future__ import annotations

from dataclasses import replace
from functools import partial

from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.application.fomod import (
    CandidateOrigin,
    CommitFomodCandidates,
    FomodCandidateSet,
    FomodTranslationCandidate,
)
from transbridge.application.io import Provenance
from transbridge.application.tasks import TaskCancelled
from transbridge.converter.translation_entry_collection import TranslationEntryCollection

from .plugin_ai_candidates import prepare_ai_draft
from .plugin_migration import plugin_rows
from .stages.cancellation import raise_if_cancelled
from .translation_failure import provider_failure


def _fill(rows, entries, plan, translate, *, review, plugin, locale, cancellation, cache):
    # Reuse only an identical record and field in the same plugin scope within this run.
    pending = {}
    groups = {}
    for key, row in rows.items():
        if not review.can_translate(row):
            continue
        scope = (plugin.stem.casefold(), row.original, row.context, row.identity)
        if scope in cache:
            rows[key] = replace(row, translation=cache[scope], source="changed" if row.needs_review else "ai")
        else:
            pending[key] = scope
            groups.setdefault(scope, key)
    if not pending:
        return
    working = prepare_ai_draft(
        entries, replace(plan, selected=tuple(c for c in plan.selected if c.entry_key not in pending))
    )
    error = ""
    if cache.get(None):
        error = cache[None]
    else:
        try:
            translate(working, plugin, cancellation, target_locale=locale, entry_keys=frozenset(groups.values()))
        except Exception as exc:
            raise_if_cancelled(cancellation)
            failure = provider_failure(exc)
            if failure is None:
                raise
            error, outage = failure
            if outage:
                cache[None] = error
    raise_if_cancelled(cancellation)
    for key, scope in pending.items():
        item = working.get(groups[scope])
        row = rows[key]
        if item and item.translation and item.translation.strip():
            cache[scope] = item.translation
            rows[key] = replace(row, translation=item.translation, source="changed" if row.needs_review else "ai")
        else:
            rows[key] = replace(
                row,
                source="changed" if row.needs_review else "failed",
                reason=(row.reason + " " + (error or "未收到有效译文")).strip(),
            )


def prepare_decisions(pair, source, entries, plan, result, *, review, translate, locale, cancellation, cache, write):
    rows = plugin_rows(pair, source, entries, plan, review, locale)
    if translate:
        _fill(
            rows,
            entries,
            plan,
            translate,
            review=review,
            plugin=pair.new,
            locale=locale,
            cancellation=cancellation,
            cache=cache,
        )
    selected = []
    dictionary = {c.entry_key: c for c in plan.selected}
    for entry in entries:
        key = entry.identity
        row = rows.get(key)
        if row is None:
            continue
        review.add(row)
        if row.needs_review:
            result.needs_review.append(row.key)
        if not row.translation or row.needs_review or row.source == "keep":
            result.unresolved += int(row.source != "keep")
            continue
        if row.source == "dictionary" and key in dictionary and dictionary[key].translation == row.translation:
            candidate = dictionary[key]
        else:
            origin = {
                "old": CandidateOrigin.KEY_MIGRATION,
                "history": CandidateOrigin.KEY_MIGRATION,
                "ai": CandidateOrigin.AI,
                "dictionary": CandidateOrigin.TRANSLATION_MEMORY,
            }.get(row.source, CandidateOrigin.MANUAL)
            candidate = FomodTranslationCandidate(
                key,
                entry.revision,
                row.translation,
                row.stage,
                origin,
                (Provenance(plan.run_id, "fomod-plugin", "ai-fallback" if row.source == "ai" else row.source),),
            )
        selected.append(candidate)
        result.inherited += int(candidate.origin == CandidateOrigin.KEY_MIGRATION)
        result.dict_applied += int(candidate.origin == CandidateOrigin.TRANSLATION_MEMORY)
        result.ai_translated += int(candidate.origin == CandidateOrigin.AI)
        for proof in candidate.source_chain:
            result.provenance_sources[proof.source] = result.provenance_sources.get(proof.source, 0) + 1
    if not review.needs_review and not review.options.analyze_only:
        review.defer(
            partial(_write, write, pair.new, source, FomodCandidateSet(plan.run_id, tuple(selected)), cancellation)
        )


def _write(write, path, source, plan, cancellation):
    raise_if_cancelled(cancellation)
    collection = TranslationEntryCollection(source.collection_entries())
    commit = CommitFomodCandidates(collection).execute(
        plan,
        RequestContext(
            "fomod-pipeline",
            run_id=plan.run_id,
            permissions=frozenset({"entry.translation.write", "entry.stage.write"}),
        ),
        cancellation,
    )
    if commit.outcome is OperationOutcome.CANCELLED:
        raise TaskCancelled("FOMOD plugin candidate commit cancelled")
    if commit.outcome is OperationOutcome.FAILED:
        codes = ",".join(item.code for item in commit.diagnostics)
        raise RuntimeError(f"FOMOD_CANDIDATE_COMMIT_FAILED:{codes}")
    write(path, collection, source=source, stop_event=cancellation, run_id=plan.run_id)
