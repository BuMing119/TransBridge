# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from typing import Any

from transbridge.application.io import EntryKey, EntryRevision

from ..workload_models import canonical_hash
from .checkpoint import PostProcessCheckpoint, PostProcessCheckpointEntry


def checkpoint_entry_from_candidate(candidate: Any, *, phase: str, accepted: bool) -> PostProcessCheckpointEntry:
    """Build a checkpoint entry from a PostProcessCandidate value object."""
    text = candidate.text
    entry_key = candidate.entry_key.to_dict()
    return PostProcessCheckpointEntry(
        entry_key=entry_key,
        stage=candidate.stage,
        phase=phase,
        text=text,
        candidate_sha256=canonical_hash({
            "entry_key": entry_key,
            "phase": phase,
            "text": text,
            **(
                {"terminology_plugin_id": candidate.terminology_plugin_id}
                if candidate.terminology_plugin_id is not None
                else {}
            ),
            **({"report_details": dict(candidate.report_details)} if candidate.report_details else {}),
        }),
        accepted=accepted,
        original=candidate.original,
        before_text=candidate.before_text,
        before_revision=candidate.before_revision.value,
        phases=tuple(candidate.phases),
        context=candidate.context,
        terminology_plugin_id=candidate.terminology_plugin_id,
        report_details=candidate.report_details,
    )


def restore_candidates_from_checkpoint(checkpoint: PostProcessCheckpoint) -> tuple[Any, ...]:
    """Rebuild candidate values from a checkpoint without replaying LLM calls."""
    from ..postprocess_snapshot import PostProcessCandidate

    restored = []
    for entry in checkpoint.entries:
        if entry.candidate_hash() != entry.candidate_sha256:
            raise ValueError("post-process checkpoint candidate integrity check failed")
        restored.append(
            PostProcessCandidate(
                run_id=checkpoint.run_id,
                entry_key=EntryKey.from_dict(entry.entry_key),
                before_revision=EntryRevision(entry.before_revision),
                original=entry.original,
                before_text=entry.before_text,
                text=entry.text,
                stage=entry.stage,
                phases=entry.phases,
                accepted=entry.accepted,
                context=entry.context,
                terminology_plugin_id=entry.terminology_plugin_id,
                report_details=entry.report_details,
            )
        )
    return tuple(restored)
