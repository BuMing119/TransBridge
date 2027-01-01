# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Root-confined JSON repositories with safe migration and quarantine."""

from __future__ import annotations

import hashlib
from typing import cast

from ..filesystem import (
    PersistenceFilesystemPort,
    RepositoryPaths,
    session_record_io,
    staging_replace,
    verified_copy,
)
from ..ids import EntityKind, EntityRef
from ..migration import migrate_to_current
from ..models import (
    SCHEMA_VERSION,
    FutureSchemaResult,
    LoadedRecord,
    LoadResult,
    MigrationReport,
    QuarantineRef,
    QuarantineResult,
    ReadOnlyWriteRefused,
    SchemaValidationError,
    UnsupportedSchemaResult,
)
from ..project_record_guard import record_matches
from ..project_write_lock import ProjectWriteLock, project_write_lock_for
from ..schema import parse_json_bytes, serialize_document, validate_v2, version_of
from ..schema_versions import schema_version_for
from ..validated_reads import decode_validated_read, remember_validated_read, validated_read, validated_record_version
from .exceptions import RecordContentConflict


class JsonRepository[RefT, DtoT]:
    """Generic implementation behind typed Project/Variant/Session facades."""

    def __init__(
        self,
        root: str,
        filesystem: PersistenceFilesystemPort,
        *,
        kind: EntityKind,
        dto_type: type[DtoT],
    ) -> None:
        self._filesystem = filesystem
        self._paths = RepositoryPaths(root, filesystem)
        self._kind = kind
        self._dto_type = dto_type
        self._mutation_lock = project_write_lock_for(root, filesystem)

    @property
    def root(self) -> str:
        return self._paths.root

    @property
    def mutation_lock(self) -> ProjectWriteLock:
        """Lock shared by repositories targeting the same persistence root."""

        return self._mutation_lock

    def path_for(self, ref: RefT) -> str:
        self._check_ref(ref)
        return self._paths.record(ref)

    def read_snapshot(self, ref: RefT) -> DtoT:
        """Validate a record without writing migrations, backups or quarantine files."""

        return cast(DtoT, self.read_snapshot_record(ref).value)

    def read_snapshot_record(self, ref: RefT) -> LoadedRecord:
        """Read a detached DTO and the hash of its actual persisted source bytes.

        ``migrated`` marks a legacy document normalized only in memory. Such a
        view cannot seed current-schema evidence or bypass load-time migration.
        """
        path = self.path_for(ref)
        with session_record_io(ref, path):
            raw = self._filesystem.read_bytes(path)
        cached = validated_read(self, ref, raw)
        if cached is not None:
            return cached
        document = parse_json_bytes(raw)
        if ref.kind is not EntityKind.SESSION and version_of(document) < schema_version_for(ref.kind):
            document = migrate_to_current(document, ref).document
            return LoadedRecord(ref, validate_v2(document, ref), hashlib.sha256(raw).hexdigest(), migrated=True)
        return decode_validated_read(self, ref, raw, validate=validate_v2, document=document)

    def load(self, ref: RefT) -> LoadResult:
        self._check_ref(ref)
        path = self.path_for(ref)
        raw = self._filesystem.read_bytes(path)
        cached = validated_read(self, ref, raw)
        if cached is not None:
            return cached
        digest = hashlib.sha256(raw).hexdigest()
        try:
            document = parse_json_bytes(raw)
            version = version_of(document)
        except SchemaValidationError as exc:
            return self._quarantine(ref, path, raw, digest, exc)

        supported = schema_version_for(ref.kind)
        if version > supported:
            identity_error = _validate_future_identity(document, ref)
            if identity_error is not None:
                return self._quarantine(ref, path, raw, digest, identity_error)
            return FutureSchemaResult(ref=ref, found_version=version, supported_version=supported)

        if version == supported:
            try:
                return decode_validated_read(self, ref, raw, validate=validate_v2, document=document)
            except SchemaValidationError as exc:
                return self._quarantine(ref, path, raw, digest, exc)

        if ref.kind is EntityKind.SESSION:
            return UnsupportedSchemaResult(ref=ref, found_version=version, supported_version=supported)

        backup_path = self._paths.backup(ref, digest, version)
        verified_copy(
            self._filesystem,
            self._paths,
            ref,
            backup_path,
            raw,
            digest=digest,
            purpose="backup",
        )
        try:
            draft = migrate_to_current(document, ref)
            value = validate_v2(draft.document, ref)
        except SchemaValidationError as exc:
            return self._quarantine(ref, path, raw, digest, exc)

        migrated_raw = serialize_document(draft.document)
        migrated_digest = hashlib.sha256(migrated_raw).hexdigest()
        staging_replace(
            self._filesystem,
            self._paths,
            ref,
            path,
            migrated_raw,
            token=migrated_digest,
            purpose="migration",
        )
        report = MigrationReport(
            entity_type=ref.kind,
            identity=ref.identity.value,
            from_version=version,
            to_version=SCHEMA_VERSION,
            original_hash=digest,
            backup_path=backup_path,
            defaults=draft.defaults,
            dropped_fields=draft.dropped_fields,
            conflicts=draft.conflicts,
        )
        remember_validated_read(self, migrated_raw, LoadedRecord(ref, value, migrated_digest), full_schema=True)
        return LoadedRecord(
            ref,
            value,
            migrated_digest,
            migrated=True,
            migration_report=report,
        )

    def save(self, ref: RefT, value: DtoT) -> LoadedRecord:
        self._check_ref(ref)
        if not isinstance(value, self._dto_type):
            raise TypeError(f"{self._kind.value} repository received the wrong DTO type")
        document = value.envelope.to_dict()
        if self._kind is EntityKind.PROJECT and version_of(document) == 2:
            document = migrate_to_current(document, ref).document
        raw = serialize_document(document)
        validated = decode_validated_read(self, ref, raw, validate=validate_v2, remember=False, reuse_unchanged=True)
        digest = validated.source_hash
        path = self.path_for(ref)
        self._validate_record_links(ref, validated.value)
        self._assert_writable_destination(ref, path)
        staging_replace(
            self._filesystem,
            self._paths,
            ref,
            path,
            raw,
            token=digest,
            purpose="save",
            durable=ref.kind is EntityKind.SESSION,
        )
        return remember_validated_read(self, raw, validated)

    def delete(self, ref: RefT) -> None:
        """Delete one validated record after its owning aggregate dropped the reference."""

        self._check_ref(ref)
        path = self.path_for(ref)
        self._assert_writable_destination(ref, path)
        with session_record_io(ref, path):
            self._filesystem.remove(path, missing_ok=False)

    def restore_bytes_if_match(
        self,
        ref: RefT,
        raw: bytes,
        *,
        expected_revision: int,
        expected_source_hash: str,
    ) -> LoadedRecord:
        """Restore an exact verified preimage only over the expected published bytes."""

        self._check_ref(ref)
        with self._mutation_lock:
            try:
                current = self.load(ref)
            except FileNotFoundError as exc:
                raise RecordContentConflict(expected_revision, expected_source_hash, None, None) from exc
            if not isinstance(current, LoadedRecord):
                raise RecordContentConflict(expected_revision, expected_source_hash, None, None)
            actual_revision = current.value.envelope.revision
            if actual_revision != expected_revision or current.source_hash != expected_source_hash:
                raise RecordContentConflict(
                    expected_revision,
                    expected_source_hash,
                    actual_revision,
                    current.source_hash,
                )
            restored = decode_validated_read(self, ref, raw, validate=validate_v2, remember=False, reuse_unchanged=True)
            if not isinstance(restored.value, self._dto_type):
                raise TypeError("restored persistence preimage has the wrong DTO type")
            self._validate_record_links(ref, current.value)
            self._validate_record_links(ref, restored.value)
            digest = hashlib.sha256(raw).hexdigest()
            path = self.path_for(ref)
            staging_replace(
                self._filesystem,
                self._paths,
                ref,
                path,
                raw,
                token=digest,
                purpose="restore",
            )
            remember_validated_read(self, raw, restored)
            loaded = self.load(ref)
            if not isinstance(loaded, LoadedRecord) or loaded.source_hash != digest:
                raise RuntimeError("restored persistence preimage could not be verified")
            return loaded

    def _validate_record_links(self, ref: RefT, value: DtoT) -> None:
        """Repositories owning external content verify references before replacing either record."""

    def _assert_writable_destination(self, ref: RefT, path: str) -> None:
        if not self._filesystem.exists(path):
            return
        existing = self._filesystem.read_bytes(path)
        supported = schema_version_for(ref.kind)
        cached = validated_record_version(self, ref, existing)
        if cached is not None and ref.kind is not EntityKind.SESSION:
            return
        try:
            document = parse_json_bytes(existing)
            version = version_of(document)
        except SchemaValidationError as exc:
            raise ReadOnlyWriteRefused(
                "INVALID_EXISTING_RECORD",
                "Refusing to overwrite an invalid persistence record.",
            ) from exc
        if version > supported:
            raise ReadOnlyWriteRefused(
                "FUTURE_SCHEMA_READ_ONLY",
                "Refusing to overwrite a future-schema persistence record.",
            )
        if version != supported:
            if ref.kind is EntityKind.SESSION:
                raise ReadOnlyWriteRefused(
                    "UNSUPPORTED_SCHEMA_READ_ONLY", "Refusing to overwrite an unsupported Session record."
                )
            raise ReadOnlyWriteRefused(
                "MIGRATION_REQUIRED",
                "Load and migrate the legacy record before saving current-schema data.",
            )
        try:
            current = decode_validated_read(self, ref, existing, validate=validate_v2, document=document)
            self._validate_record_links(ref, current.value)
        except SchemaValidationError as exc:
            raise ReadOnlyWriteRefused(
                "INVALID_EXISTING_RECORD",
                "Refusing to overwrite a mismatched or invalid persistence record.",
            ) from exc

    def _quarantine(
        self,
        ref: RefT,
        source_path: str,
        raw: bytes,
        digest: str,
        error: SchemaValidationError,
    ) -> QuarantineResult:
        quarantine_path = self._paths.quarantine_payload(ref, digest)
        report_path = self._paths.quarantine_report(ref, digest)
        reason = _safe_reason(error)
        report = serialize_document({
            "schema_version": SCHEMA_VERSION,
            "entity_type": "quarantine-report",
            "id": ref.identity.value,
            "revision": 0,
            "data": {
                "source_path": source_path,
                "original_hash": digest,
                "reason_code": error.code,
                "reason": reason,
                "pointer": error.pointer,
                "source_retained": True,
                "recovery": "Keep the source read-only; repair it or restore a verified backup.",
            },
        })
        payload_created = False
        try:
            payload_created = verified_copy(
                self._filesystem,
                self._paths,
                ref,
                quarantine_path,
                raw,
                digest=digest,
                purpose="quarantine-payload",
            )
            verified_copy(
                self._filesystem,
                self._paths,
                ref,
                report_path,
                report,
                digest=hashlib.sha256(report).hexdigest(),
                purpose="quarantine-report",
            )
        except Exception:
            if payload_created:
                try:
                    self._filesystem.remove(quarantine_path, missing_ok=True)
                except Exception:
                    pass
            raise
        return QuarantineResult(
            ref,
            QuarantineRef(quarantine_path, report_path, digest),
            error.code,
            reason,
        )

    def _check_ref(self, ref: EntityRef) -> None:
        if ref.kind is not self._kind:
            raise TypeError(f"{self._kind.value} repository received a {ref.kind.value} reference")

    def _recover_before_load_side_effects(self, ref) -> LoadedRecord | None:
        raw = self._filesystem.read_bytes(self.path_for(ref))
        cached = validated_read(self, ref, raw)
        if cached is not None:
            return cached
        try:
            document = parse_json_bytes(raw)
            version = version_of(document)
            supported = schema_version_for(ref.kind)
            if version > supported:
                return
            if version == supported:
                # The caller still owns the read lease. Reuse this validated
                # read rather than parsing and validating the same file again.
                return decode_validated_read(self, ref, raw, validate=validate_v2, document=document)
        except SchemaValidationError:
            pass
        self._mutation_lock.recover()
        return None

    def _save_matching_revision(
        self, ref: RefT, value: DtoT, expected_revision: int, expected_source_hash: str | None, conflict_type
    ) -> LoadedRecord:
        """Check the persisted version and replace it in the same root transaction."""
        with self._mutation_lock:
            try:
                current = JsonRepository.load(self, ref)
            except FileNotFoundError as exc:
                raise conflict_type(expected_revision, None) from exc
            if not isinstance(current, LoadedRecord):
                raise conflict_type(expected_revision, None)
            if not record_matches(current, expected_revision, expected_source_hash):
                raise conflict_type(
                    expected_revision,
                    current.value.envelope.revision,
                    expected_source_hash=expected_source_hash,
                    actual_source_hash=current.source_hash,
                )
            return JsonRepository.save(self, ref, value)


def _validate_future_identity(document: dict[str, object], ref: EntityRef) -> SchemaValidationError | None:
    identity = document.get("id")
    entity_type = document.get("entity_type")
    if identity != ref.identity.value:
        return SchemaValidationError(
            "FUTURE_REFERENCE_ID_MISMATCH",
            "Future-schema identity does not match the requested reference.",
            pointer="/id",
        )
    if entity_type != ref.kind.value:
        return SchemaValidationError(
            "FUTURE_ENTITY_TYPE_MISMATCH",
            "Future-schema entity type does not match the repository.",
            pointer="/entity_type",
        )
    return None


def _safe_reason(error: SchemaValidationError) -> str:
    location = error.pointer or "/"
    return f"Persistence validation failed at {location}."
