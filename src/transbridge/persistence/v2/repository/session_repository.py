# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Session persistence with transcript checks and per-session write leases."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import hashlib
from typing import cast

from ..filesystem import PersistenceFilesystemPort
from ..ids import EntityKind, SessionRef
from ..models import (
    LoadedRecord,
    LoadResult,
    PersistenceV2Error,
    ReadOnlyWriteRefused,
    SchemaValidationError,
    SessionDto,
)
from ..session_archives import validated_request_material
from ..session_write_lease import session_write_lease
from .json_repository import JsonRepository


class SessionRepository(JsonRepository[SessionRef, SessionDto]):
    def __init__(self, root: str, filesystem: PersistenceFilesystemPort) -> None:
        super().__init__(root, filesystem, kind=EntityKind.SESSION, dto_type=SessionDto)

    def read_snapshot(self, ref: SessionRef) -> SessionDto:
        return cast(SessionDto, self.read_snapshot_record(ref).value)

    def read_snapshot_record(self, ref: SessionRef) -> LoadedRecord:
        record = super().read_snapshot_record(ref)
        self._validate_attachments(ref, cast(SessionDto, record.value))
        return record

    @contextmanager
    def write_transaction(self, ref: SessionRef) -> Iterator[None]:
        """Keep revision checks and publication inside one shared, fenced boundary."""
        self._check_ref(ref)
        try:
            with self._mutation_lock, session_write_lease(self.root, ref.identity.value, self._filesystem):
                yield
        except ReadOnlyWriteRefused as exc:
            if exc.code != "PROJECT_WRITER_BUSY":
                raise
            raise ReadOnlyWriteRefused(
                "SESSION_WRITER_BUSY", "Another process owns this Session's root write boundary; reload and retry."
            ) from exc

    def load(self, ref: SessionRef) -> LoadResult:
        # Loading old data publishes migrations, so it uses the same write lease.
        with self.write_transaction(ref):
            loaded = super().load(ref)
            if isinstance(loaded, LoadedRecord):
                try:
                    self._validate_attachments(ref, loaded.value)
                except SchemaValidationError as exc:
                    path = self.path_for(ref)
                    raw = self._filesystem.read_bytes(path)
                    return self._quarantine(ref, path, raw, hashlib.sha256(raw).hexdigest(), exc)
            return loaded

    def save(self, ref: SessionRef, value: SessionDto) -> LoadedRecord:
        with self.write_transaction(ref):
            self._validate_attachments(ref, value, publishing=True)
            return super().save(ref, value)

    def delete(self, ref: SessionRef) -> None:
        with self.write_transaction(ref):
            super().delete(ref)

    def _validate_attachments(self, ref: SessionRef, value: SessionDto, *, publishing: bool = False) -> None:
        from transbridge.application.assistant_requests.transcript import TranscriptManifest
        from transbridge.persistence.assistant_transcript_store import AssistantTranscriptStore

        data = value.envelope.data
        try:
            manifest = TranscriptManifest.from_dict(data.get("transcript_manifest", {}))
            store = AssistantTranscriptStore(self.root, self._filesystem)
            store.validate(ref.identity.value, manifest)
            state = data.get("assistant_state", {})
            # A preview must verify the owner before hydrating request details.
            # Check archive compatibility here only on the authorized write path.
            if publishing and isinstance(state, dict):
                validated_request_material(ref.identity.value, value.envelope.schema_version, state, manifest, store)
        except (KeyError, TypeError, ValueError, OSError, PersistenceV2Error) as exc:
            raise SchemaValidationError(
                "SESSION_ATTACHMENTS_INVALID",
                "Session transcript references are invalid, unavailable, or corrupt; keep this record read-only.",
                pointer="/data/transcript_manifest",
            ) from exc
