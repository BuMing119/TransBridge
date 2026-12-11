# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Variant reads and revision-checked writes under the shared root lock."""

from __future__ import annotations

from ..filesystem import PersistenceFilesystemPort
from ..ids import EntityKind, VariantRef
from ..models import LoadedRecord, LoadResult, VariantDto
from ..project_record_guard import RecordVersion
from ..validated_reads import validated_record_version
from .exceptions import VariantRevisionConflict
from .json_repository import JsonRepository


class VariantRepository(JsonRepository[VariantRef, VariantDto]):
    def __init__(self, root: str, filesystem: PersistenceFilesystemPort) -> None:
        super().__init__(root, filesystem, kind=EntityKind.VARIANT, dto_type=VariantDto)

    def save(self, ref: VariantRef, value: VariantDto) -> LoadedRecord:
        with self._mutation_lock:
            return super().save(ref, value)

    def load(self, ref: VariantRef) -> LoadResult:
        with self._mutation_lock.reading():
            loaded = self._recover_before_load_side_effects(ref)
            return loaded if loaded is not None else super().load(ref)

    def read_snapshot(self, ref: VariantRef) -> VariantDto:
        with self._mutation_lock.reading():
            return super().read_snapshot(ref)

    def read_snapshot_record(self, ref: VariantRef) -> LoadedRecord:
        with self._mutation_lock.reading():
            return super().read_snapshot_record(ref)

    def _read_validated_version(self, ref: VariantRef) -> RecordVersion | None:
        """Recheck disk for exact evidence without reconstructing a detached DTO."""
        with self._mutation_lock.reading():
            raw = self._filesystem.read_bytes(self.path_for(ref))
            return validated_record_version(self, ref, raw)

    def save_if_revision(
        self,
        ref: VariantRef,
        value: VariantDto,
        *,
        expected_revision: int,
        expected_source_hash: str | None = None,
    ) -> LoadedRecord:
        """Replace one Variant only when its persisted revision still matches."""

        return self._save_matching_revision(
            ref, value, expected_revision, expected_source_hash, VariantRevisionConflict
        )

    def delete(self, ref: VariantRef) -> None:
        with self._mutation_lock:
            super().delete(ref)
