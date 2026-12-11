# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Budget the actual review-stage content while preserving stable entry order."""

from __future__ import annotations

from transbridge.application.io.identity import EntryKey, SourceNamespace
from transbridge.application.translation.entry_alias import ai_entry_id
from transbridge.application.translation.token_batching import ContentTokenCounter, StableContentBatcher

from .base import PostProcessIssue
from .config import PostProcessorConfig


def _stable_entry_key(value: object) -> EntryKey:
    identity = getattr(value, "identity", None)
    if isinstance(identity, EntryKey):
        return identity
    local_key = str(getattr(value, "key", None) or getattr(value, "id", ""))
    return EntryKey(SourceNamespace.legacy(), local_key)


def _quality_gate_content(entry: object) -> tuple[str, ...]:
    return (
        str(getattr(entry, "original", "") or ""),
        str(getattr(entry, "translation", "") or ""),
        str(getattr(entry, "context", "") or ""),
    )


def _issue_content(issue: object) -> tuple[str, ...]:
    return tuple(str(getattr(issue, field, "") or "") for field in ("issue_type", "severity", "message", "suggestion"))


def _refinement_content(entry: object, issues_by_entry: dict[str, list[PostProcessIssue]]) -> tuple[str, ...]:
    fields = list(_quality_gate_content(entry))
    for issue in issues_by_entry.get(ai_entry_id(entry), ()):
        fields.extend(_issue_content(issue))
    return tuple(fields)


def _arbitration_content(context: object) -> tuple[str, ...]:
    entry = getattr(context, "entry")
    refine = getattr(context, "refine_result", None)
    polish = getattr(context, "polish_result", None)
    fields = [
        str(getattr(entry, "original", "") or ""),
        str(getattr(entry, "translation", "") or ""),
        str(getattr(refine, "refined_translation", "") or ""),
        str(getattr(polish, "polished_translation", "") or ""),
        str(getattr(entry, "context", "") or ""),
        str(getattr(context, "quality_gate_verdict", "") or ""),
    ]
    for issue in getattr(context, "original_issues", ()):
        fields.extend(_issue_content(issue))
    for fix in getattr(refine, "fixes_applied", ()) if refine is not None else ():
        fields.extend(
            str(getattr(fix, field, "") or "") for field in ("issue_type", "original_problem", "fix_description")
        )
    for change in getattr(polish, "changes", ()) if polish is not None else ():
        if isinstance(change, dict):
            fields.extend(str(change.get(field, "") or "") for field in ("aspect", "before", "after", "reason"))
        else:
            fields.append(str(change))
    return tuple(fields)


class ReviewBatchPlanner:
    def __init__(self, config: PostProcessorConfig, counter: ContentTokenCounter):
        self._config = config
        self._counter = counter

    def quality_gate(self, entries):
        return self._plan(entries, self._config.quality_gate_batch_size, _quality_gate_content)

    def refinement(self, entries, issues_by_entry):
        return self._plan(
            entries, self._config.refinement_batch_size, lambda entry: _refinement_content(entry, issues_by_entry)
        )

    def polish(self, entries):
        return self._plan(entries, self._config.polish_batch_size, _quality_gate_content)

    def arbitration(self, contexts):
        return self._plan(
            contexts,
            self._config.arbitration_batch_size,
            _arbitration_content,
            key=lambda ctx: _stable_entry_key(ctx.entry),
        )

    def _plan(self, items, max_items, content, *, key=_stable_entry_key):
        plan = StableContentBatcher(self._counter, self._config.max_tokens_per_batch, max_items=max_items).plan(
            items, key=key, content=content
        )
        return [list(batch.items) for batch in plan.batches]
