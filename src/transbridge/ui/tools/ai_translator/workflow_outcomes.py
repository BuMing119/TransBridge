# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Final task-draft evidence, independent of provider success and project merge."""

from itertools import batched, chain

from transbridge.application.local_logs import LogGroup
from transbridge.application.translation.entry_alias import ai_entry_id

from .source_outcome import SourceOutcome


def _translations(records):
    for record in records:
        yield {
            "entry_key": record.entry_key.to_dict(),
            "stage": record.stage,
            "status": record.status,
            "translation": record.text,
            "reason": record.reason,
        }


def _polish(result: SourceOutcome):
    for entry in result.task.polish_entries:
        candidate = result.polish.get(ai_entry_id(entry))
        if candidate is not None:
            yield {
                "entry_key": entry.identity.to_dict(),
                "verdict": getattr(candidate, "verdict", None),
                "candidate": getattr(candidate, "polished_translation", None),
                "review_status": getattr(candidate, "review_status", None),
            }


def log_translations(group: LogGroup, records, *, polish=()) -> None:
    if not group.enabled:
        return
    try:
        for batch in batched(chain(_translations(records), polish), 128):
            group.event("draft_entries", entries=batch)
    except Exception as exc:
        group.mark_incomplete()
        group.event("incomplete", error=type(exc).__name__)


def log_source_outcome(group: LogGroup, result: SourceOutcome, *, task_id: str) -> str:
    if result.cancelled:
        status = "cancelled"
    elif result.error or (result.failed_keys and len(result.failed_keys) == len(result.task.entries)):
        status = "failed"
    elif result.failed_keys:
        status = "partial"
    else:
        status = "completed"
    group.event("draft_result", task_id=task_id, source=result.task.key, status=status, failed=result.failed_keys)
    log_translations(group, getattr(result.translation, "entry_outcomes", {}).values(), polish=_polish(result))
    return status
