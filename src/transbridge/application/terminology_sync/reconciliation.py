# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prove unknown remote writes from an observed terminology snapshot."""

from collections import defaultdict

from transbridge.application.ports.paratranz_terms import ParaTranzTerm, ParaTranzTermSnapshot

from .execution_models import TerminologySyncItemOutcome, TerminologySyncItemStatus
from .mapping import content_equal, remote_content
from .plan_models import TerminologySyncAction, TerminologySyncPlanItem


def reconcile_remote_writes(
    items: tuple[TerminologySyncPlanItem, ...], snapshot: ParaTranzTermSnapshot
) -> tuple[TerminologySyncItemOutcome, ...]:
    """Return one result per item in order, without dispatching a write."""
    by_id = {term.remote_id: term for term in snapshot.items}
    creates: dict[str, list[ParaTranzTerm]] = defaultdict(list)
    if any(item.action is TerminologySyncAction.CREATE_REMOTE and item.local is not None for item in items):
        for term in snapshot.items:
            creates[remote_content(term.entry).digest].append(term)
    return tuple(_item_outcome(item, by_id, creates) for item in items)


def _item_outcome(
    item: TerminologySyncPlanItem, by_id: dict[int, ParaTranzTerm], creates: dict[str, list[ParaTranzTerm]]
) -> TerminologySyncItemOutcome:
    matched = None
    if item.action is TerminologySyncAction.CREATE_REMOTE and item.local is not None:
        candidates = creates.get(item.local.digest, ())
        if len(candidates) == 1:
            matched = candidates[0]
    elif item.action is TerminologySyncAction.UPDATE_REMOTE and item.remote_id is not None:
        candidate = by_id.get(item.remote_id)
        if (
            candidate is not None
            and item.local is not None
            and content_equal(item.local, remote_content(candidate.entry))
        ):
            matched = candidate
    elif item.action is TerminologySyncAction.DELETE_REMOTE and item.remote_id not in by_id:
        return TerminologySyncItemOutcome(
            item.item_id,
            item.action,
            TerminologySyncItemStatus.RECONCILED,
            "REMOTE_DELETE_RECONCILED",
            "fresh remote snapshot confirms the managed term is absent",
            remote_id=item.remote_id,
        )
    if matched is not None:
        return TerminologySyncItemOutcome(
            item.item_id,
            item.action,
            TerminologySyncItemStatus.RECONCILED,
            "REMOTE_WRITE_RECONCILED",
            "fresh remote snapshot confirms the intended terminology content",
            remote_id=matched.remote_id,
            remote_revision=matched.server_revision,
            remote_observed_digest=matched.observed_digest,
        )
    return TerminologySyncItemOutcome(
        item.item_id,
        item.action,
        TerminologySyncItemStatus.UNKNOWN,
        "REMOTE_OUTCOME_STILL_UNKNOWN",
        "fresh remote snapshot cannot uniquely prove the previous write outcome",
        remote_id=item.remote_id,
    )
