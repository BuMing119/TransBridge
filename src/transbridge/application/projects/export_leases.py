# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One-shot export receipts. The project lifecycle holds its lock for each operation."""

from collections.abc import Callable
from typing import Any

from transbridge.application.contracts import DomainError, ErrorCategory, OperationResult, RequestContext

from .models import ActiveProject, ExportRevisionLease


def _revision(active: ActiveProject | None, generation: int) -> tuple[int, str, str, int] | None:
    if active is None or active.variant is None or active.formal_variant_ref is None:
        return None
    return (
        generation,
        active.project_ref.identity.value,
        active.formal_variant_ref.identity.value,
        active.variant.revision,
    )


class ExportLeaseRegistry:
    def __init__(self) -> None:
        self._leases: dict[str, ExportRevisionLease] = {}

    def clear(self) -> None:
        self._leases.clear()

    def acquire(
        self, active: ActiveProject | None, generation: int, issue_token: Callable[[], str], context: RequestContext
    ) -> OperationResult[dict[str, Any]]:
        revision = _revision(active, generation)
        if revision is None:
            return OperationResult.failed(
                DomainError(
                    ErrorCategory.PREREQUISITE, "ACTIVE_VARIANT_REQUIRED", "Export requires an active Variant."
                ),
                run_id=context.run_id,
            )
        generation, project_id, variant_id, variant_revision = revision
        token = issue_token()
        lease: ExportRevisionLease = {
            "token": token,
            "owner_id": context.owner_id,
            "generation": generation,
            "project_id": project_id,
            "variant_id": variant_id,
            "variant_revision": variant_revision,
        }
        self._leases[token] = lease
        return OperationResult.completed(lease.copy(), run_id=context.run_id)

    def consume(
        self, token: str, active: ActiveProject | None, generation: int, context: RequestContext
    ) -> OperationResult[dict[str, Any]]:
        lease = self._leases.get(token)
        if lease is None:
            return OperationResult.failed(
                DomainError(
                    ErrorCategory.CONFLICT,
                    "EXPORT_REVISION_LEASE_INVALID",
                    "The export revision lease is unknown or already consumed.",
                ),
                run_id=context.run_id,
            )
        if lease["owner_id"] != context.owner_id:
            return OperationResult.failed(
                DomainError(
                    ErrorCategory.PERMISSION,
                    "EXPORT_REVISION_LEASE_OWNER_MISMATCH",
                    "The export revision lease belongs to another owner.",
                ),
                run_id=context.run_id,
            )
        del self._leases[token]
        expected = lease["generation"], lease["project_id"], lease["variant_id"], lease["variant_revision"]
        if _revision(active, generation) != expected:
            return OperationResult.failed(
                DomainError(
                    ErrorCategory.CONFLICT,
                    "EXPORT_VARIANT_REVISION_CHANGED",
                    "The active Variant changed during export; publication must fail or retry.",
                ),
                run_id=context.run_id,
            )
        return OperationResult.completed(lease, run_id=context.run_id)
