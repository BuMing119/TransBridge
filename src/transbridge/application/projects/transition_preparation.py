# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prepare an isolated lifecycle candidate and own its provisional leases.

The lifecycle invokes this slice while holding its state lock. No active state,
projection, or persistence pointer is published here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from types import EllipsisType
from typing import TYPE_CHECKING

from transbridge.application.contracts import DomainError, ErrorCategory, RequestContext

from .models import (
    ActiveProject,
    DirtyDecision,
    LifecycleActivation,
    LifecycleLease,
    PreparedTransition,
    TransitionTarget,
    project_with_active_variant,
)
from .ports import CandidateLoaderPort, LifecycleLeasePort

if TYPE_CHECKING:
    from .provisioning import ProjectProvisioningCommit

type ActiveSignature = tuple[str, int, str | None, int | None] | None


@dataclass(frozen=True, slots=True)
class PreparedState:
    public: PreparedTransition
    candidate: ActiveProject | None
    leases: tuple[LifecycleLease, ...]
    old_signature: ActiveSignature
    activation: LifecycleActivation | None = None


def resolve_transition_decision(
    target: TransitionTarget,
    context: RequestContext,
    active: ActiveProject | None,
    *,
    dirty_decision: DirtyDecision | None,
    expected_active_signature: ActiveSignature | EllipsisType,
) -> DirtyDecision | None:
    """Return the action required before loading a candidate, without changing active state."""
    if dirty_decision is not None and not isinstance(dirty_decision, DirtyDecision):
        try:
            dirty_decision = DirtyDecision(dirty_decision)
        except ValueError as exc:
            raise DomainError(
                ErrorCategory.INPUT, "DIRTY_DECISION_INVALID", "Dirty decision must be save, discard, or cancel."
            ) from exc
    if (
        context.project_id is not None
        and target.project_ref is not None
        and context.project_id != target.project_ref.identity.value
    ):
        raise DomainError(
            ErrorCategory.PERMISSION, "PROJECT_CONTEXT_MISMATCH", "The request context targets a different Project."
        )
    if (
        context.variant_id is not None
        and target.variant_ref is not None
        and context.variant_id != target.variant_ref.identity.value
    ):
        raise DomainError(
            ErrorCategory.PERMISSION, "VARIANT_CONTEXT_MISMATCH", "The request context targets a different Variant."
        )
    if expected_active_signature is not Ellipsis and expected_active_signature != active_signature(active):
        raise DomainError(
            ErrorCategory.CONFLICT,
            "PREPARED_TRANSITION_STALE",
            "The active lifecycle changed while the target Project was being prepared.",
        )
    if active is None or not active.dirty:
        return None
    if dirty_decision is None:
        raise DomainError(
            ErrorCategory.PREREQUISITE,
            "DIRTY_DECISION_REQUIRED",
            "The active Project or Variant has unpersisted changes and requires an explicit decision.",
        )
    return dirty_decision


def require_owned_transition(prepared: PreparedState | None, context: RequestContext) -> PreparedState:
    """Both commit and discard must validate ownership before consuming the token."""
    if prepared is None:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "PREPARED_TRANSITION_INVALID",
            "The prepared transition is unknown, expired, or already consumed.",
        )
    if prepared.public["owner_id"] != context.owner_id:
        raise DomainError(
            ErrorCategory.PERMISSION,
            "PREPARED_TRANSITION_OWNER_MISMATCH",
            "The prepared transition belongs to another owner.",
        )
    return prepared


def validate_provisioning_candidate(
    provisioning: ProjectProvisioningCommit,
    candidate: ActiveProject,
    active: ActiveProject | None,
    *,
    generation: int,
    expected_generation: int,
    expected_active_signature: ActiveSignature,
) -> None:
    if expected_generation != generation or expected_active_signature != active_signature(active):
        raise DomainError(
            ErrorCategory.CONFLICT,
            "PROJECT_PROVISIONING_STALE",
            "The active lifecycle changed after the Project preview was prepared.",
        )
    if active is not None and active.dirty:
        raise DomainError(
            ErrorCategory.PREREQUISITE,
            "ACTIVE_SAVE_REQUIRED",
            "Save or discard the active Project changes before creating another Project.",
        )
    if candidate.project_ref != provisioning.project_ref:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "PROJECT_PROVISIONING_CANDIDATE_MISMATCH",
            "The prepared Project candidate does not match its persistence mutation.",
        )
    if candidate.formal_variant_ref != provisioning.variant_ref or candidate.variant is None:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "PROJECT_PROVISIONING_VARIANT_MISMATCH",
            "The prepared default Variant does not match its persistence mutation.",
        )
    if candidate.variant.snapshot() != provisioning.variant:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "PROJECT_PROVISIONING_SNAPSHOT_MISMATCH",
            "The prepared Variant changed before Project publication.",
        )


def prepare_transition_candidate(
    target: TransitionTarget,
    context: RequestContext,
    *,
    loader: CandidateLoaderPort,
    leases: LifecycleLeasePort,
    active: ActiveProject | None,
    generation: int,
    create_token: Callable[[], str],
    prepare_candidate: Callable[[ActiveProject | None], None] | None = None,
) -> PreparedState:
    """Return a fully prepared candidate or release every provisional lease."""
    acquired: tuple[LifecycleLease, ...] = ()
    try:
        acquired = leases.acquire(target, context)
        if any(lease.owner_id != context.owner_id for lease in acquired):
            raise DomainError(
                ErrorCategory.PERMISSION,
                "LIFECYCLE_LEASE_OWNER_MISMATCH",
                "A lifecycle lease was issued to a different owner.",
            )
        candidate = None if target.project_ref is None else loader.prepare_candidate(target, context)
        candidate = _validate_candidate(target, candidate, acquired)
        if prepare_candidate is not None:
            prepare_candidate(candidate)
        token = create_token()
        public: PreparedTransition = {
            "token": token,
            "owner_id": context.owner_id,
            "expected_generation": generation,
            "old": None if active is None else active.summary(),
            "candidate": None if candidate is None else candidate.summary(),
            "target": target.to_dict(),
            "leases": [lease.lease_id for lease in acquired],
        }
        return PreparedState(public, candidate, acquired, active_signature(active))
    except Exception:
        release_leases(leases, acquired)
        raise


def _validate_candidate(
    target: TransitionTarget,
    candidate: ActiveProject | None,
    leases: tuple[LifecycleLease, ...],
) -> ActiveProject | None:
    if target.project_ref is None:
        if candidate is not None:
            raise ValueError("close transition must not materialize a candidate")
        return None
    if candidate is None or candidate.project_ref != target.project_ref:
        raise ValueError("candidate Project does not match the transition target")
    if candidate.formal_variant_ref != target.variant_ref:
        raise ValueError("candidate Variant does not match the transition target")
    if target.snapshot_ref is not None and candidate.source_ref != target.snapshot_ref:
        raise ValueError("snapshot candidate does not retain its read-only source reference")
    if candidate.leases:
        raise ValueError("candidate loader must not retain hidden lifecycle leases")
    project = project_with_active_variant(candidate.project, target.variant_ref)
    return replace(candidate, project=project, source_ref=target.snapshot_ref, leases=leases)


def release_leases(port: LifecycleLeasePort, leases: tuple[LifecycleLease, ...]) -> bool:
    """Best-effort cleanup that does not replace the original operation error."""
    if not leases:
        return False
    try:
        port.release(leases)
    except Exception:  # noqa: BLE001 - the caller can surface release failure as a warning
        return True
    return False


def active_signature(active: ActiveProject | None) -> ActiveSignature:
    if active is None:
        return None
    return (
        active.project_ref.identity.value,
        active.project.envelope.revision,
        None if active.formal_variant_ref is None else active.formal_variant_ref.identity.value,
        None if active.variant is None else active.variant.revision,
    )


__all__ = [
    "ActiveSignature",
    "PreparedState",
    "active_signature",
    "prepare_transition_candidate",
    "release_leases",
    "resolve_transition_decision",
    "require_owned_transition",
    "validate_provisioning_candidate",
]
