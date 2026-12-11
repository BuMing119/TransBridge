# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Derive persisted link revisions from confirmed or uncertain remote term writes."""

from __future__ import annotations

from dataclasses import replace

from .execution_models import TerminologySyncItemOutcome
from .models import (
    TerminologySyncItemLink,
    TerminologySyncItemLinkUpdate,
    TerminologySyncOutcome,
    TerminologySyncOwnership,
    TerminologySyncTombstone,
)
from .plan_models import TerminologySyncAction, TerminologySyncPlan, TerminologySyncPlanItem


def unknown_link_update(
    plan: TerminologySyncPlan,
    item: TerminologySyncPlanItem,
    outcome: TerminologySyncItemOutcome,
    previous: TerminologySyncItemLink | None,
) -> TerminologySyncItemLinkUpdate:
    if previous is not None:
        link = replace(
            previous,
            revision=previous.revision + 1,
            remote_revision=outcome.remote_revision or previous.remote_revision,
            remote_observed_digest=outcome.remote_observed_digest or previous.remote_observed_digest,
            last_outcome=TerminologySyncOutcome.UNKNOWN,
        )
        return TerminologySyncItemLinkUpdate(link, previous.revision)
    if item.local is None or item.local_term_id is None:
        raise ValueError("an unknown first write requires a stable local terminology anchor")
    link = TerminologySyncItemLink(
        line_id=plan.line_id,
        item_id=item.item_id,
        revision=0,
        local_term_id=item.local_term_id,
        local_version_id=plan.local_version_id,
        local_content_digest=item.local.digest,
        remote_id=outcome.remote_id or item.remote_id,
        remote_revision=outcome.remote_revision,
        remote_observed_digest=outcome.remote_observed_digest,
        common_content_digest=None,
        scope=item.local.scope,
        ownership=TerminologySyncOwnership.MANAGED,
        last_outcome=TerminologySyncOutcome.UNKNOWN,
    )
    return TerminologySyncItemLinkUpdate(link, None)


def confirmed_link_update(
    plan: TerminologySyncPlan,
    item: TerminologySyncPlanItem,
    outcome: TerminologySyncItemOutcome,
    previous: TerminologySyncItemLink | None,
) -> TerminologySyncItemLinkUpdate:
    if item.action is TerminologySyncAction.DELETE_REMOTE:
        if previous is None:
            raise ValueError("managed delete requires an existing sync item link")
        link = replace(
            previous,
            revision=previous.revision + 1,
            remote_revision=outcome.remote_revision or previous.remote_revision,
            remote_observed_digest=outcome.remote_observed_digest or previous.remote_observed_digest,
            tombstone=TerminologySyncTombstone.BOTH_DELETED,
            last_outcome=TerminologySyncOutcome.CONFIRMED,
        )
        return TerminologySyncItemLinkUpdate(link, previous.revision)
    assert item.local is not None
    remote_id = outcome.remote_id or item.remote_id
    assert remote_id is not None
    revision = 0 if previous is None else previous.revision + 1
    link = TerminologySyncItemLink(
        line_id=plan.line_id,
        item_id=item.item_id,
        revision=revision,
        local_term_id=item.local_term_id,
        local_version_id=plan.local_version_id,
        local_content_digest=item.local.digest,
        remote_id=remote_id,
        remote_revision=outcome.remote_revision,
        remote_observed_digest=outcome.remote_observed_digest or item.local.digest,
        common_content_digest=item.local.digest,
        scope=item.local.scope,
        ownership=TerminologySyncOwnership.MANAGED,
        tombstone=TerminologySyncTombstone.LIVE,
        last_outcome=TerminologySyncOutcome.CONFIRMED,
    )
    return TerminologySyncItemLinkUpdate(link, None if previous is None else previous.revision)
