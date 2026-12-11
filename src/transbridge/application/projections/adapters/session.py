# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass

from transbridge.application.sessions import SessionLifecycleService, SessionSnapshot

from ..models import ProjectionSnapshot
from ..store import ProjectionStore


def session_projection(
    snapshot: SessionSnapshot | None,
    *,
    persisted_revision: int | None = None,
) -> ProjectionSnapshot | None:
    if snapshot is None:
        return None
    values = {
        "session_id": snapshot.ref.identity.value,
        "name": snapshot.name,
        "messages": list(snapshot.visible_messages()),
        "backend_history": list(snapshot.backend_messages()),
        "backend_summary": snapshot.backend_summary,
        "assistant_state": snapshot.assistant_data(),
        "transcript_manifest": snapshot.transcript_data(),
        "controller": snapshot.controller.to_dict(),
        "project_id": None if snapshot.project_id is None else snapshot.project_id.value,
        "variant_id": None if snapshot.variant_id is None else snapshot.variant_id.value,
        "pending_approvals": [item.to_dict() for item in snapshot.approvals],
        "job_refs": [item.to_dict() for item in snapshot.jobs],
        "recovery": snapshot.recovery.value,
        "degradation_reasons": list(snapshot.degradation_reasons),
    }
    return ProjectionSnapshot(
        f"session:{snapshot.ref.identity.value}",
        snapshot.revision,
        snapshot.revision if persisted_revision is None else persisted_revision,
        values,
    )


@dataclass(slots=True)
class SessionProjectionPublisher:
    store: ProjectionStore
    lifecycle: SessionLifecycleService | None = None

    def bind(self, lifecycle: SessionLifecycleService) -> None:
        self.lifecycle = lifecycle
        self.rebuild()

    def __call__(self, snapshot: SessionSnapshot | None) -> None:
        self.rebuild()

    def rebuild(self) -> None:
        active = None if self.lifecycle is None else self.lifecycle.active
        snapshot = None if active is None else active.aggregate.snapshot()
        persisted = None if active is None else active.persisted_revision
        self.store.rebuild(session_projection(snapshot, persisted_revision=persisted))
