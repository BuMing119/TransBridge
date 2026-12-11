# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Project reads and revision-checked writes under the shared root lock."""

from __future__ import annotations

from ..filesystem import PersistenceFilesystemPort
from ..ids import EntityKind, ProjectRef
from ..models import LoadedRecord, LoadResult, ProjectDto
from .exceptions import ProjectRevisionConflict
from .json_repository import JsonRepository


class ProjectRepository(JsonRepository[ProjectRef, ProjectDto]):
    def __init__(self, root: str, filesystem: PersistenceFilesystemPort) -> None:
        super().__init__(root, filesystem, kind=EntityKind.PROJECT, dto_type=ProjectDto)

    def save(self, ref: ProjectRef, value: ProjectDto) -> LoadedRecord:
        with self._mutation_lock:
            return super().save(ref, value)

    def load(self, ref: ProjectRef) -> LoadResult:
        # Legacy loads can publish migrations, and reads must not observe a
        # different process's partially published activation.
        with self._mutation_lock.reading():
            loaded = self._recover_before_load_side_effects(ref)
            return loaded if loaded is not None else super().load(ref)

    def read_snapshot(self, ref: ProjectRef) -> ProjectDto:
        with self._mutation_lock.reading():
            return super().read_snapshot(ref)

    def read_snapshot_record(self, ref: ProjectRef) -> LoadedRecord:
        with self._mutation_lock.reading():
            return super().read_snapshot_record(ref)

    def save_if_revision(
        self,
        ref: ProjectRef,
        value: ProjectDto,
        *,
        expected_revision: int,
        expected_source_hash: str | None = None,
    ) -> LoadedRecord:
        """Replace one Project only when its persisted revision still matches."""

        return self._save_matching_revision(
            ref, value, expected_revision, expected_source_hash, ProjectRevisionConflict
        )

    def delete(self, ref: ProjectRef) -> None:
        with self._mutation_lock:
            super().delete(ref)
