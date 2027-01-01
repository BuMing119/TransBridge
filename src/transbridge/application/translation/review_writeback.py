# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Publish reviewed drafts together against the revisions used for review."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING
from uuid import uuid4

from transbridge.application.contracts import RequestContext
from transbridge.application.io.identity import Provenance
from transbridge.application.io.mutation import ChangeSet, CollectionMutationPort, EntryPatch, MutationStatus

if TYPE_CHECKING:
    from transbridge.converter.translation_entry import TranslationEntry


def commit_review_entries(collection: CollectionMutationPort, entries: Iterable[TranslationEntry]) -> None:
    patches = []
    revisions = []
    for entry in entries:
        patches.append(EntryPatch.create(entry.identity, translation=entry.translation, stage=entry.stage))
        revisions.append((entry.identity, entry.revision))
    if not patches:
        return
    run_id = f"ai-review-{uuid4().hex}"
    context = RequestContext(
        "ai-review", run_id=run_id, permissions=frozenset({"entry.translation.write", "entry.stage.write"})
    )
    changes = ChangeSet(run_id, tuple(patches), tuple(revisions), Provenance(run_id, context.owner_id, "ai-review"))
    result = collection.apply(changes, context)
    if result.status is not MutationStatus.APPLIED:
        details = "；".join(f"{item.code} {item.message}" for item in result.diagnostics)
        raise RuntimeError(f"校对结果未写入，请刷新词条后重试。{details or result.status}")
