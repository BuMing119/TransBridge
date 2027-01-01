# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass, field
from threading import RLock
from typing import Any

from transbridge.application.projects import (
    ActiveProject,
    LifecycleEvent,
    ProjectLifecycleService,
    project_paratranz_binding,
    variant_catalog,
)
from transbridge.application.projects.nexus_binding import project_nexus_binding

from ..models import ProjectionSnapshot
from ..project_entries import ProjectEntryProjection
from ..store import ProjectionStore


def project_projection(
    active: ActiveProject | None, *, entry_projector: ProjectEntryProjection | None = None
) -> ProjectionSnapshot | None:
    if active is None:
        if entry_projector is not None:
            entry_projector.rows(None)
        return None
    summary = active.summary()
    variant = None if active.variant is None else active.variant.snapshot()
    values: dict[str, Any] = dict(summary)
    variants = variant_catalog(active.project)
    paratranz_binding = project_paratranz_binding(active.project)
    nexus_binding = project_nexus_binding(active.project)
    values.update({
        "project_name": str(active.project.envelope.data.get("name", "")),
        "sources": [dict(value) for value in active.project.envelope.data.get("sources", ())],
        "missing_inputs": [item.to_dict() for item in active.missing_inputs],
        "active_variant_id": active.project.envelope.data.get("active_variant_id"),
        "variants": [item.to_dict() for item in variants],
        "entries": (
            entry_projector.frozen_rows(variant)
            if entry_projector is not None
            else []
            if variant is None
            else [entry.to_dict() for entry in variant.entries]
        ),
        "label_library": {} if variant is None else variant.label_library_data(),
        "paratranz_binding": None if paratranz_binding is None else paratranz_binding.to_dict(),
        "nexus_binding": None if nexus_binding is None else nexus_binding.to_dict(),
    })
    aggregate_revision = active.project.envelope.revision
    persisted_revision = active.persisted_project_revision
    if variant is not None:
        aggregate_revision += variant.revision
        persisted_revision += active.persisted_variant_revision or 0
    return ProjectionSnapshot(
        f"project:{active.project_ref.identity.value}",
        aggregate_revision,
        min(persisted_revision, aggregate_revision),
        values,
    )


@dataclass(slots=True)
class ProjectProjectionPublisher:
    store: ProjectionStore
    lifecycle: ProjectLifecycleService | None = None
    _entry_projector: ProjectEntryProjection = field(default_factory=ProjectEntryProjection, init=False, repr=False)
    _prepared: tuple[ActiveProject | None, ProjectEntryProjection] | None = field(default=None, init=False, repr=False)
    _lock: Any = field(default_factory=RLock, init=False, repr=False)

    def prepare(self, candidate: ActiveProject | None) -> ProjectionSnapshot | None:
        """Prepare one detached view; the caller must discard it in its operation's finally block.

        Committing the exact candidate promotes its immutable entry rows. Project
        metadata is still rebuilt from the committed document, including any
        persistence acknowledgements or changes to its mutable JSON fields.
        """
        with self._lock:
            self._prepared = None
            projector = ProjectEntryProjection()
            snapshot = project_projection(candidate, entry_projector=projector)
            self._prepared = candidate, projector
            return snapshot

    def discard_prepared(self) -> None:
        """Release any uncommitted candidate without disturbing the active row cache."""
        with self._lock:
            self._prepared = None

    def bind(self, lifecycle: ProjectLifecycleService) -> None:
        self.lifecycle = lifecycle
        self.rebuild()

    def __call__(self, event: LifecycleEvent) -> None:
        self.rebuild()

    def rebuild(self) -> None:
        active = None if self.lifecycle is None else self.lifecycle.active
        with self._lock:
            prepared = self._prepared
            if prepared is not None:
                candidate, projector = prepared
                if (
                    active is not None
                    and candidate is not None
                    and active.project is candidate.project
                    and active.variant is candidate.variant
                ):
                    self._entry_projector = projector
                    self._prepared = None
            if active is None:
                self._prepared = None
            self.store.rebuild(project_projection(active, entry_projector=self._entry_projector))
