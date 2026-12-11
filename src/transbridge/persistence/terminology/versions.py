# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Version membership, effective pointers, and history on a guarded terminology connection."""

from __future__ import annotations

from collections.abc import Callable
import sqlite3

from transbridge.application.terminology.errors import (
    CursorStaleError,
    DigestCollisionError,
    RepositoryConflictError,
    TerminologyNotFoundError,
)
from transbridge.application.terminology.identity import canonical_digest
from transbridge.application.terminology.models import (
    BuildResult,
    CanonicalDiff,
    TermDecision,
    TerminologyVersion,
    TerminologyVersionRef,
)
from transbridge.application.terminology.ports import Page, PageRequest, SnapshotCursor

from .queries import keyset_page
from .version_writes import insert_canonical_diff, insert_version, set_effective_version, version_key_for


class VersionStore:
    """The repository encloses operations in its lock and opens the write transaction."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        require_project: Callable[[str], None],
        decode: Callable,
        mark_corrupt: Callable[[str], None],
    ) -> None:
        self._connection = connection
        self._require_project = require_project
        self._decode = decode
        self._mark_corrupt = mark_corrupt

    def publish_version(
        self,
        version: TerminologyVersion,
        *,
        expected_effective_version_id: str | None,
    ) -> TerminologyVersionRef:
        build_row = self._connection.execute(
            "SELECT payload_json FROM builds WHERE build_key = ? AND content_digest = ?",
            (version.build_ref.build_key, version.build_ref.content_digest),
        ).fetchone()
        if build_row is None:
            raise TerminologyNotFoundError("build result was not found")
        self._decode(str(build_row["payload_json"]), BuildResult).require_publishable()
        effective = self.effective_ref(version.ref.project_id, version.ref.variant_id)
        actual_id = None if effective is None else effective.version_id
        if actual_id != expected_effective_version_id:
            raise RepositoryConflictError(
                f"expected effective version {expected_effective_version_id!r}, found {actual_id!r}"
            )
        if version.parent_version_id != actual_id:
            raise RepositoryConflictError("published version parent must be the current effective version")
        key = version_key_for(version.ref.variant_id, version.ref.version_id)
        row = self._connection.execute(
            "SELECT payload_json FROM versions WHERE version_key = ?",
            (key,),
        ).fetchone()
        if row is not None:
            existing = self._decode(str(row["payload_json"]), TerminologyVersion)
            if existing != version:
                raise DigestCollisionError(version.ref.version_id)
        else:
            insert_version(self._connection, key, version)
            insert_canonical_diff(self._connection, key, version)
        set_effective_version(self._connection, key, version)
        return version.ref

    def get_version(self, ref: TerminologyVersionRef) -> TerminologyVersion:
        self._require_project(ref.project_id)
        row = self._connection.execute(
            "SELECT content_digest, payload_json FROM versions WHERE version_key = ?",
            (version_key_for(ref.variant_id, ref.version_id),),
        ).fetchone()
        if row is None or str(row["content_digest"]) != ref.content_digest:
            raise TerminologyNotFoundError("terminology version was not found")
        version = self._decode(str(row["payload_json"]), TerminologyVersion)
        if version.ref != ref:
            raise TerminologyNotFoundError("terminology version content digest is inconsistent")
        return version

    def effective_version(self, project_id: str, variant_id: str) -> TerminologyVersion | None:
        self._require_project(project_id)
        ref = self.effective_ref(project_id, variant_id)
        return None if ref is None else self.get_version(ref)

    def direct_canonical_diff(
        self,
        parent_ref: TerminologyVersionRef,
        target_ref: TerminologyVersionRef,
    ) -> CanonicalDiff | None:
        """Load the persisted diff when ``parent_ref`` directly precedes ``target_ref``.

        Early schema-v2 assets may not have the separately indexed diff row because the
        pre-production ``publish_version`` path only embedded it in the version payload.
        Those assets retain a read-compatible fallback through ``get_version``.
        """

        if (parent_ref.project_id, parent_ref.variant_id) != (target_ref.project_id, target_ref.variant_id):
            raise RepositoryConflictError("terminology versions belong to different Project/Variant lines")
        self._require_project(parent_ref.project_id)
        self._require_version_ref(parent_ref)
        self._require_version_ref(target_ref)
        row = self._connection.execute(
            "SELECT v.parent_version_key, d.content_digest AS diff_digest, d.payload_json AS diff_payload "
            "FROM versions v LEFT JOIN canonical_diffs d ON d.version_key = v.version_key "
            "WHERE v.version_key = ?",
            (version_key_for(target_ref.variant_id, target_ref.version_id),),
        ).fetchone()
        if row is None:  # pragma: no cover - reference validation above establishes the row
            raise TerminologyNotFoundError("terminology version was not found")
        if row["parent_version_key"] != version_key_for(parent_ref.variant_id, parent_ref.version_id):
            return None
        if row["diff_payload"] is None:
            return self.get_version(target_ref).canonical_diff
        diff = self._decode(str(row["diff_payload"]), CanonicalDiff)
        if (
            diff.parent_version_id != parent_ref.version_id
            or diff.target_version_id != target_ref.version_id
            or diff.content_digest != str(row["diff_digest"])
        ):
            self._mark_corrupt("canonical diff binding is inconsistent")
        return diff

    def list_terms(self, ref: TerminologyVersionRef, request: PageRequest = PageRequest()) -> Page[TermDecision]:
        self._require_version_ref(ref)
        return keyset_page(
            self._connection,
            table="version_terms",
            owner_column="version_key",
            owner_value=version_key_for(ref.variant_id, ref.version_id),
            snapshot_digest=ref.content_digest,
            request=request,
            decode=lambda payload: self._decode(payload, TermDecision),
        )

    def list_versions(
        self,
        project_id: str,
        variant_id: str,
        request: PageRequest = PageRequest(),
    ) -> Page[TerminologyVersionRef]:
        self._require_project(project_id)
        rows = self._connection.execute(
            "SELECT version_id, content_digest FROM versions "
            "WHERE project_id = ? AND variant_id = ? ORDER BY version_id",
            (project_id, variant_id),
        ).fetchall()
        refs = tuple(
            TerminologyVersionRef(
                version_id=str(row["version_id"]),
                project_id=project_id,
                variant_id=variant_id,
                content_digest=str(row["content_digest"]),
            )
            for row in rows
        )
        snapshot = canonical_digest(refs, namespace="terminology.version-list.v1")
        cursor = request.cursor
        if cursor is not None and (
            cursor.snapshot_digest != snapshot or cursor.query_fingerprint != request.query_fingerprint
        ):
            raise CursorStaleError("cursor does not belong to this snapshot and query")
        if cursor is not None and cursor.sort_values != (cursor.stable_id,):
            raise CursorStaleError("cursor sort key does not match the stable keyset order")
        after = None if cursor is None else cursor.stable_id
        eligible = tuple(ref for ref in refs if after is None or ref.version_id > after)
        items = eligible[: request.limit]
        next_cursor = None
        if len(eligible) > len(items) and items:
            last = items[-1].version_id
            next_cursor = SnapshotCursor(snapshot, request.query_fingerprint, (last,), last)
        return Page(items, snapshot, next_cursor, len(refs))

    def _require_version_ref(self, ref: TerminologyVersionRef) -> None:
        self._require_project(ref.project_id)
        row = self._connection.execute(
            "SELECT content_digest, project_id FROM versions WHERE version_key = ?",
            (version_key_for(ref.variant_id, ref.version_id),),
        ).fetchone()
        if row is None or str(row["content_digest"]) != ref.content_digest or str(row["project_id"]) != ref.project_id:
            raise TerminologyNotFoundError("terminology version was not found")

    def effective_ref(self, project_id: str, variant_id: str) -> TerminologyVersionRef | None:
        row = self._connection.execute(
            "SELECT v.version_id, v.content_digest FROM effective_versions e "
            "JOIN versions v ON v.version_key = e.version_key "
            "WHERE e.project_id = ? AND e.variant_id = ?",
            (project_id, variant_id),
        ).fetchone()
        return (
            None
            if row is None
            else TerminologyVersionRef(
                version_id=str(row["version_id"]),
                project_id=project_id,
                variant_id=variant_id,
                content_digest=str(row["content_digest"]),
            )
        )
