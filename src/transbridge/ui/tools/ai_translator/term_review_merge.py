# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Merge repaired term outcomes into a new source result without changing the prior snapshot."""

from __future__ import annotations

from copy import copy
from dataclasses import is_dataclass, replace

from transbridge.application.contracts import OperationOutcome
from transbridge.application.translation.entry_alias import ai_entry_id


def merge_reviewed_outcome(outcome, pending, replacements, diagnostics):
    translation = copy(outcome.translation)
    polish = dict(outcome.polish)
    failed_keys = list(outcome.failed_keys)
    translated = {}
    for key, candidate in pending.items():
        result = replacements[key]
        if result.status != "succeeded":
            failed_keys.append(key)
        if candidate.polish:
            previous = polish[ai_entry_id(candidate.entry)]
            success = result.status == "succeeded"
            review = dict(result.review_details)
            metadata = {
                name: review[name]
                for name in (
                    "review_status",
                    "review_reason",
                    "detected_issues",
                    "review_reference_terms",
                    "review_contract_version",
                    "review_before_text",
                )
                if name in review
            }
            polish[ai_entry_id(candidate.entry)] = _replace_polish(
                previous,
                polished_translation=result.text
                if success
                else getattr(previous, "original_translation", candidate.entry.translation),
                candidate_translation=result.text if success else candidate.text,
                target_stage=result.stage,
                verdict=getattr(previous, "verdict", "pass") if success else "error",
                processing_status="completed" if success else result.status,
                note="\n".join(filter(None, (getattr(previous, "note", ""), result.reason))),
                **metadata,
            )
        else:
            if result.status == "succeeded":
                previous = translation.entry_outcomes[result.entry_key]
                result = replace(
                    result, reason="\n".join(dict.fromkeys(filter(None, (previous.reason, result.reason))))
                )
            translated[result.entry_key] = result
    if translated:
        unfinished = sum(item.status != "succeeded" for item in translated.values())
        failures = [item for item in translated.values() if item.status == "failed"]
        translation.entry_outcomes = {**translation.entry_outcomes, **translated}
        translation.success_count = max(0, getattr(translation, "success_count", 0) - unfinished)
        translation.failed_count = getattr(translation, "failed_count", 0) + len(failures)
        translation.failed_entries = [
            *getattr(translation, "failed_entries", ()),
            *(
                f"{ai_entry_id(pending[key].entry)}: {item.reason}"
                for key, item in replacements.items()
                if not pending[key].polish and item.status == "failed"
            ),
        ]
        translation.post_process_result = _update_snapshot(
            getattr(translation, "post_process_result", None), translated, diagnostics, translation
        )
    return replace(
        outcome,
        translation=translation,
        polish=polish,
        polish_summary=None,
        failed_keys=tuple(dict.fromkeys(failed_keys)),
        diagnostics=(*outcome.diagnostics, *diagnostics),
        cancelled=outcome.cancelled or any(item.status == "cancelled" for item in replacements.values()),
        snapshot=None,
        record_snapshot=None,
        report=None,
    )


def _replace_polish(previous, **changes):
    if is_dataclass(previous):
        return replace(previous, **changes)
    # Legacy test/adapter objects implement the same structural result contract.
    result = copy(previous)
    for name, value in changes.items():
        setattr(result, name, value)
    return result


def _update_snapshot(snapshot, replacements, diagnostics, translation):
    if snapshot is None:
        return None
    candidates = []
    for candidate in snapshot.candidates:
        result = replacements.get(candidate.entry_key)
        if result is not None:
            details = dict(candidate.report_details)
            details.update(result.review_details)
            details.update(
                processing_status="completed" if result.status == "succeeded" else result.status,
                result_status="pending" if result.status == "succeeded" else result.status,
                note=result.reason,
            )
            candidate = replace(
                candidate,
                text=result.text,
                stage=result.stage,
                accepted=result.status == "succeeded",
                report_details=tuple(details.items()),
            )
        candidates.append(candidate)
    cancelled = any(item.status == "cancelled" for item in replacements.values())
    failed = sum(item.status == "failed" for item in replacements.values())
    accepted = sum(candidate.accepted for candidate in candidates)
    status = (
        OperationOutcome.CANCELLED
        if cancelled
        else (OperationOutcome.PARTIAL if accepted else OperationOutcome.FAILED)
        if failed
        else snapshot.outcome
    )
    summary = dict(snapshot.run_spec_summary)
    if "translation_counts" in summary:
        summary["translation_counts"] = {
            **summary["translation_counts"],
            "succeeded": translation.success_count,
            "failed": translation.failed_count,
        }
    return replace(
        snapshot,
        candidates=tuple(candidates),
        accepted_count=accepted,
        outcome=status,
        diagnostics=(*snapshot.diagnostics, *diagnostics),
        failure_count=snapshot.failure_count + failed,
        run_spec_summary=summary,
    )
