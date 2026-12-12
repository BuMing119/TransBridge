# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Retry evidence and freshness checks for interrupted terminology synchronization."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from transbridge.application.ports.paratranz_terms import ParaTranzTerm, ParaTranzTermSnapshot
from transbridge.application.terminology.effective import EffectiveSnapshotStatus

from .execution_models import TerminologySyncItemOutcome, TerminologySyncItemStatus, TerminologySyncRetryToken
from .mapping import content_equal, remote_content
from .models import TerminologySyncItemLink, TerminologySyncMode, TerminologySyncOutcome
from .plan_models import TerminologySyncAction, TerminologySyncPlan
from .planner import TerminologySyncPlanner, TerminologySyncPlannerInput
from .use_case import AuthorizedTerminologySyncPlan, TerminologySyncPlanStaleError


def build_retry_token(
    authorized: AuthorizedTerminologySyncPlan,
    outcomes: Sequence[TerminologySyncItemOutcome],
    *,
    previous: TerminologySyncRetryToken | None,
    baseline_revision: int,
    remote_snapshot: ParaTranzTermSnapshot | None = None,
) -> TerminologySyncRetryToken | None:
    confirmed = tuple(
        sorted(
            set(() if previous is None else previous.confirmed_item_ids)
            | {item.item_id for item in outcomes if item.status.confirmed}
        )
    )
    unknown = tuple(item.item_id for item in outcomes if item.status is TerminologySyncItemStatus.UNKNOWN)
    pending = tuple(item for item in outcomes if item.status.retryable)
    if not unknown and not pending:
        return None
    plan = authorized.plan
    observations = () if previous is None else previous.remote_observations
    expected_snapshot_digest = None
    if plan.mode is TerminologySyncMode.BIDIRECTIONAL and remote_snapshot is not None:
        observations = _retry_observations(remote_snapshot, outcomes, observations)
        # A read-only reconciliation supplies the exact post-write snapshot for the retry.
        if not unknown and not any(
            item.status is TerminologySyncItemStatus.SUCCEEDED and item.action.executable_remote for item in outcomes
        ):
            expected_snapshot_digest = remote_snapshot.observed_digest
    return TerminologySyncRetryToken(
        plan.line_id,
        plan.target_identity,
        plan.plan_hash,
        authorized.owner_id,
        confirmed,
        unknown,
        baseline_revision,
        pending_outcomes=pending if unknown else (),
        remote_observations=observations,
        expected_remote_snapshot_digest=expected_snapshot_digest,
    )


def _retry_observations(
    snapshot: ParaTranzTermSnapshot,
    outcomes: Sequence[TerminologySyncItemOutcome],
    previous: tuple[tuple[int, str | None, str], ...],
) -> tuple[tuple[int, str | None, str], ...]:
    """Keep the original list evidence until a confirmed write replaces that term."""
    observed = {key: (revision, digest) for key, revision, digest in previous}
    written_after_read = set()
    for outcome in outcomes:
        if outcome.status.confirmed and outcome.action.executable_remote and outcome.remote_id is not None:
            observed.pop(outcome.remote_id, None)
            if outcome.status is TerminologySyncItemStatus.SUCCEEDED:
                written_after_read.add(outcome.remote_id)
    for term in snapshot.items:
        # Reconciliation can supply the first post-write observation, but it
        # cannot authorize a different revision of an unrelated inbound item.
        if term.remote_id not in written_after_read:
            observed.setdefault(term.remote_id, (term.server_revision, term.observed_digest))
    return tuple((key, revision, digest) for key, (revision, digest) in sorted(observed.items()))


def validate_retry_token(token: TerminologySyncRetryToken, authorized: AuthorizedTerminologySyncPlan) -> None:
    plan = authorized.plan
    expected = (plan.line_id, plan.target_identity, plan.plan_hash, authorized.owner_id)
    actual = (token.line_id, token.target_identity, token.plan_hash, token.owner_id)
    if actual != expected or token.compute_digest() != token.token_digest:
        raise ValueError("retry token does not belong to the authorized terminology sync plan")
    if token.pending_outcomes:
        actions = {item.item_id: item.action for item in plan.items}
        if any(actions.get(item.item_id) is not item.action for item in token.pending_outcomes):
            raise ValueError("pending outcome does not match the authorized terminology sync plan")


def recovery_snapshot_matches(
    plan: TerminologySyncPlan, inputs: TerminologySyncPlannerInput, token: TerminologySyncRetryToken
) -> bool:
    """Bind recovery evidence to the authorized line, local version and stable remote project."""
    return (
        inputs.line.line_id == plan.line_id
        and inputs.line.target.target_id == plan.target_identity
        and inputs.local_snapshot.version_id == plan.local_version_id
        and inputs.local_snapshot.content_digest == plan.local_content_digest
        and inputs.remote_snapshot.stable
        and inputs.remote_snapshot.project_id == inputs.line.target.remote_project_id
        and (None if inputs.baseline is None else inputs.baseline.revision) == token.baseline_revision
    )


def validate_retry_inputs(
    plan: TerminologySyncPlan,
    inputs: TerminologySyncPlannerInput,
    token: TerminologySyncRetryToken,
    planner: TerminologySyncPlanner,
) -> None:
    """Allow this attempt's durable progress while rejecting changed pending work."""
    if (
        not recovery_snapshot_matches(plan, inputs, token)
        or not inputs.line.active
        or inputs.binding_revision != plan.binding_revision
        or inputs.profile.line_id != plan.line_id
        or inputs.profile.mode is not plan.mode
        or inputs.profile.revision != plan.profile_revision
        or inputs.local_snapshot.local_project_id != plan.local_project_id
        or inputs.local_snapshot.local_variant_id != plan.local_variant_id
        or inputs.local_snapshot.status is not EffectiveSnapshotStatus.READY
        or inputs.variant_mapping_conflict
    ):
        raise TerminologySyncPlanStaleError("terminology sync scope changed before retry")
    if (
        token.expected_remote_snapshot_digest is not None
        and inputs.remote_snapshot.observed_digest != token.expected_remote_snapshot_digest
    ):
        raise TerminologySyncPlanStaleError("remote snapshot changed before retry")

    if not token.confirmed_item_ids:
        # Even a failed run records a new baseline revision. With no successful
        # items that revision is the only allowed difference from the exact plan.
        current = planner.plan(inputs)
        comparable = replace(current, baseline_revision=plan.baseline_revision, plan_hash="")
        if comparable.plan_hash != plan.plan_hash:
            raise TerminologySyncPlanStaleError("terminology sync inputs changed before retry")
        if plan.mode is not TerminologySyncMode.BIDIRECTIONAL:
            return

    confirmed = set(token.confirmed_item_ids)
    links = {item.item_id: item for item in inputs.item_links if item.item_id in confirmed}
    if any(
        item_id not in links
        or links[item_id].last_outcome not in {TerminologySyncOutcome.CONFIRMED, TerminologySyncOutcome.RECONCILED}
        for item_id in confirmed
    ):
        raise TerminologySyncPlanStaleError("confirmed retry outcomes are not durable")
    remote_by_id = {term.remote_id: term for term in inputs.remote_snapshot.items}
    pending_creates = {
        item.local.normalized_original
        for item in plan.items
        if item.action is TerminologySyncAction.CREATE_REMOTE and item.item_id not in confirmed and item.local
    }
    if pending_creates and any(
        remote_content(term.entry).normalized_original in pending_creates for term in remote_by_id.values()
    ):
        raise TerminologySyncPlanStaleError("unconfirmed create now has a matching remote term")
    if plan.mode is TerminologySyncMode.BIDIRECTIONAL:
        _validate_bidirectional_snapshot(plan, token, links, remote_by_id)
        return
    for item in plan.items:
        if item.item_id in confirmed or item.action is TerminologySyncAction.CREATE_REMOTE:
            continue
        if not item.action.executable_remote and item.action is not TerminologySyncAction.ADOPT_LINK:
            continue
        current = remote_by_id.get(item.remote_id)
        if current is None or item.remote is None or not content_equal(item.remote, remote_content(current.entry)):
            raise TerminologySyncPlanStaleError("an unconfirmed remote item changed before retry")


def _validate_bidirectional_snapshot(
    plan: TerminologySyncPlan,
    token: TerminologySyncRetryToken,
    confirmed_links: dict[str, TerminologySyncItemLink],
    remote_by_id: dict[int, ParaTranzTerm],
) -> None:
    """Only confirmed writes may differ from the snapshot that supplied the inbound set."""
    observations = {key: (revision, digest) for key, revision, digest in token.remote_observations}
    expected_ids = set()
    for item in plan.items:
        remote_id, expected = item.remote_id, item.remote
        written = item.item_id in confirmed_links and item.action.executable_remote
        if written:
            # A write response can have different metadata from a list response.
            # Use the durable remote ID and the authorized content for our own writes.
            remote_id = confirmed_links[item.item_id].remote_id
            if item.remote_id is not None and item.remote_id != remote_id:
                raise TerminologySyncPlanStaleError("confirmed remote identity changed before bidirectional retry")
            expected = item.local
        if expected is None:
            continue
        current = remote_by_id.get(remote_id) if remote_id is not None else None
        if current is None or not content_equal(expected, remote_content(current.entry)):
            raise TerminologySyncPlanStaleError("remote terminology changed before bidirectional retry")
        observed = observations.get(current.remote_id)
        if (observed is not None or not written) and observed != (current.server_revision, current.observed_digest):
            raise TerminologySyncPlanStaleError("remote terminology revision changed before bidirectional retry")
        expected_ids.add(current.remote_id)
    if expected_ids != remote_by_id.keys():
        raise TerminologySyncPlanStaleError("remote terminology membership changed before bidirectional retry")


__all__ = ["build_retry_token", "recovery_snapshot_matches", "validate_retry_inputs", "validate_retry_token"]
