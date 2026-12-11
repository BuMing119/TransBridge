# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""SQLite implementation of the S02 terminology repository/query ports."""

from __future__ import annotations

from dataclasses import replace
import sqlite3
from threading import RLock
from typing import TYPE_CHECKING, Any

from transbridge.application.terminology.conflict_queries import ConflictFilter
from transbridge.application.terminology.errors import (
    CursorStaleError,
    RepositoryConflictError,
    TerminologyNotFoundError,
)
from transbridge.application.terminology.models import (
    ArtifactLedgerEntry,
    ArtifactStatus,
    BilingualEvidence,
    BuildResult,
    BuildResultRef,
    CanonicalDiff,
    ChangeLogDocument,
    ChangeLogDocumentRef,
    ConflictGroup,
    DraftRef,
    ManualAction,
    TermCandidate,
    TermDecision,
    TerminologyDraft,
    TerminologyReportSnapshot,
    TerminologyReportSnapshotManifest,
    TerminologyReportSnapshotRef,
    TerminologyVersion,
    TerminologyVersionRef,
)
from transbridge.application.terminology.ports import Page, PageRequest

from .artifacts import ArtifactLedger
from .builds import BuildStore
from .cache import TerminologyCache
from .changelog import ChangelogDocumentStore
from .codec import loads
from .conflict_queries import conflict_page
from .conflict_reads import ConflictReads
from .connection import (
    StorageMode,
    TerminologyConnectionFactory,
    TerminologyStorageError,
    TerminologyStorageReadOnlyError,
    translate_sqlite_error,
)
from .connection_lifecycle import ProjectTerminologyConnection
from .draft_browse_pages import DraftBrowsePages
from .drafts import DraftStore
from .inbound_review import SqliteInboundReviewStore
from .paths import TerminologyPaths
from .publish import SqlitePublishRepository
from .queries import keyset_page
from .report_snapshot import SqliteReportSnapshotStore
from .sync_state import SqliteTerminologySyncState
from .version_writes import (
    version_key_for as _version_key,
)
from .versions import VersionStore

if TYPE_CHECKING:
    from .draft_transactions import DraftLineStateReader, SqliteDraftTransactionAdapter


class SqliteTerminologyTransaction:
    """Short ``BEGIN IMMEDIATE`` unit used by repository mutations."""

    def __init__(self, repository: SqliteTerminologyRepository) -> None:
        self._repository = repository
        self.connection = repository._connection

    def __enter__(self) -> SqliteTerminologyTransaction:
        self._repository._ensure_writable()
        try:
            self.connection.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            raise translate_sqlite_error(exc, self._repository.storage_state) from exc
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: Any) -> bool:
        if exc is None:
            try:
                self.connection.commit()
            except sqlite3.Error as commit_error:
                self.connection.rollback()
                raise translate_sqlite_error(commit_error, self._repository.storage_state) from commit_error
            return False
        self.connection.rollback()
        if isinstance(exc, sqlite3.Error):
            raise translate_sqlite_error(exc, self._repository.storage_state) from exc
        return False


class SqliteTerminologyRepository:
    """One repository instance owns exactly one Project SQLite asset."""

    def __init__(self, factory: TerminologyConnectionFactory, project_id: str, *, writable: bool = True) -> None:
        opened = factory.open(project_id, writable=writable)
        self.project_id = project_id
        self.path = opened.path
        self.storage_state = opened.state
        self._lock = RLock()
        self._connection = ProjectTerminologyConnection(
            opened, reopen=lambda: factory.open(project_id, writable=writable), lock=self._lock
        )
        self._versions = VersionStore(
            self._connection,
            require_project=self._require_project,
            decode=self._decode,
            mark_corrupt=self._mark_corrupt,
        )
        self._builds = BuildStore(self._connection, project_id, self._decode)
        self.conflict_reads = ConflictReads(self)
        self._draft_browse = DraftBrowsePages(self)
        self.cache = TerminologyCache(self._connection)
        self.artifacts = ArtifactLedger(self._connection)
        self.changelogs = ChangelogDocumentStore(self._connection)
        self.report_snapshots = SqliteReportSnapshotStore(self._connection, build_reader=self)
        self.sync_state = SqliteTerminologySyncState(self)
        self.inbound_reviews = SqliteInboundReviewStore(self)
        from .profiles import SqliteTerminologyProfileRepository

        self.localization_profiles = SqliteTerminologyProfileRepository(self._connection, lock=self._lock)
        self._drafts = DraftStore(
            self._connection,
            project_id,
            decode=self._decode,
            effective_ref=self._versions.effective_ref,
        )
        self.publisher = SqlitePublishRepository(self)

    @classmethod
    def open(
        cls,
        root: str,
        project_id: str,
        *,
        allow_wal: bool = False,
        writable: bool = True,
    ) -> SqliteTerminologyRepository:
        return cls(
            TerminologyConnectionFactory(TerminologyPaths(root), allow_wal=allow_wal), project_id, writable=writable
        )

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def deletion_scope(self):
        """Release this project's handle until deletion commits or rolls back."""

        return self._connection.deletion_scope()

    def read_cache_token(self) -> tuple[int, int, int, bool]:
        """Invalidate decoded reads after local writes, rollback or external commits."""
        with self._lock:
            return (
                self._connection.generation,
                int(self._connection.execute("PRAGMA data_version").fetchone()[0]),
                self._connection.total_changes,
                self._connection.in_transaction,
            )

    def transaction(self) -> SqliteTerminologyTransaction:
        return SqliteTerminologyTransaction(self)

    def draft_transactions(
        self, line_reader: DraftLineStateReader, *, build: BuildResult | None = None
    ) -> SqliteDraftTransactionAdapter:
        from .draft_transactions import SqliteDraftTransactionAdapter

        return SqliteDraftTransactionAdapter(self, line_reader, build=build)

    def put_build(self, result: BuildResult) -> BuildResultRef:
        with self._lock, self.transaction():
            return self._builds.put(result)

    def get_build(self, ref: BuildResultRef) -> BuildResult:
        with self._lock:
            row = self._connection.execute(
                "SELECT content_digest, project_id, payload_json FROM builds WHERE build_key = ?",
                (ref.build_key,),
            ).fetchone()
            if row is None or str(row["content_digest"]) != ref.content_digest:
                raise TerminologyNotFoundError("build result was not found")
            self._require_project(str(row["project_id"]))
            result = self._decode(str(row["payload_json"]), BuildResult)
            if result.ref != ref:
                raise TerminologyNotFoundError("build result content digest is inconsistent")
            return result

    def latest_build(self, project_id: str, variant_id: str) -> BuildResult | None:
        """Return the newest persisted build on a Project/Variant line.

        SQLite ``rowid`` is used only as an insertion-order lookup; the
        returned immutable BuildResult remains digest-addressed.
        """

        self._require_project(project_id)
        with self._lock:
            row = self._connection.execute(
                "SELECT payload_json FROM builds WHERE project_id = ? AND variant_id = ? ORDER BY rowid DESC LIMIT 1",
                (project_id, variant_id),
            ).fetchone()
            return None if row is None else self._decode(str(row["payload_json"]), BuildResult)

    def latest_build_ref(self, project_id: str, variant_id: str) -> BuildResultRef | None:
        self._require_project(project_id)
        with self._lock:
            row = self._connection.execute(
                "SELECT build_key, content_digest FROM builds WHERE project_id = ? AND variant_id = ? "
                "ORDER BY rowid DESC LIMIT 1",
                (project_id, variant_id),
            ).fetchone()
            return None if row is None else BuildResultRef(row[0], row[1])

    def effective_ref(self, project_id: str, variant_id: str) -> TerminologyVersionRef | None:
        self._require_project(project_id)
        with self._lock:
            return self._versions.effective_ref(project_id, variant_id)

    def workbench_status(self, project_id: str, variant_id: str):
        from .workbench_status import read_workbench_status

        self._require_project(project_id)
        with self._lock:
            for _ in range(3):
                before = self.read_cache_token()
                status = read_workbench_status(self._connection, project_id, variant_id)
                if before == self.read_cache_token():
                    return status
            raise CursorStaleError("术语状态在读取期间发生变化，请刷新重试")

    def create_draft(self, draft: TerminologyDraft) -> DraftRef:
        with self._lock, self.transaction():
            return self._drafts.create(draft)

    def update_draft(self, draft: TerminologyDraft, *, expected_revision: int) -> DraftRef:
        with self._lock, self.transaction():
            return self._drafts.update(draft, expected_revision=expected_revision)

    def active_draft(self, project_id: str, variant_id: str) -> TerminologyDraft | None:
        with self._lock:
            return self._drafts.active(project_id, variant_id)

    def active_ref(self, project_id: str, variant_id: str) -> DraftRef | None:
        """Return the full mutable draft identity without decoding its contents."""
        with self._lock:
            return self._drafts.active_ref(project_id, variant_id)

    def draft_browse_page(self, query, request=PageRequest(), *, cancellation=None):
        return self._draft_browse.page(query, request, cancellation=cancellation)

    def discard_draft(self, project_id: str, variant_id: str, *, expected_revision: int) -> None:
        with self._lock, self.transaction():
            self._drafts.discard(project_id, variant_id, expected_revision=expected_revision)

    def publish_version(
        self,
        version: TerminologyVersion,
        *,
        expected_effective_version_id: str | None,
    ) -> TerminologyVersionRef:
        self._require_project(version.ref.project_id)
        with self._lock, self.transaction():
            return self._versions.publish_version(version, expected_effective_version_id=expected_effective_version_id)

    def get_version(self, ref: TerminologyVersionRef) -> TerminologyVersion:
        with self._lock:
            return self._versions.get_version(ref)

    def effective_version(self, project_id: str, variant_id: str) -> TerminologyVersion | None:
        with self._lock:
            return self._versions.effective_version(project_id, variant_id)

    def effective_version_ref(self, project_id: str, variant_id: str) -> TerminologyVersionRef | None:
        """Return the effective scalar reference without decoding its full membership."""

        return self.effective_ref(project_id, variant_id)

    def direct_canonical_diff(
        self,
        parent_ref: TerminologyVersionRef,
        target_ref: TerminologyVersionRef,
    ) -> CanonicalDiff | None:
        with self._lock:
            return self._versions.direct_canonical_diff(parent_ref, target_ref)

    def put_report_snapshot(self, snapshot: TerminologyReportSnapshot) -> TerminologyReportSnapshotRef:
        with self._lock, self.transaction():
            self.get_build(snapshot.build_ref)
            return self.report_snapshots.put_report_snapshot(snapshot)

    def get_report_snapshot(self, ref: TerminologyReportSnapshotRef) -> TerminologyReportSnapshot:
        with self._lock:
            return self.report_snapshots.get_report_snapshot(ref)

    def get_report_manifest(self, ref: TerminologyReportSnapshotRef) -> TerminologyReportSnapshotManifest:
        with self._lock:
            return self.report_snapshots.get_report_manifest(ref)

    def put_changelog(self, document: ChangeLogDocument) -> ChangeLogDocumentRef:
        self._require_project(document.version_ref.project_id)
        with self._lock, self.transaction():
            self.get_version(document.version_ref)
            return self.changelogs.put(
                document,
                version_key=_version_key(document.version_ref.variant_id, document.version_ref.version_id),
            )

    def get_changelog(self, ref: ChangeLogDocumentRef) -> ChangeLogDocument:
        with self._lock:
            return self.changelogs.get(ref)

    def put_artifact(self, entry: ArtifactLedgerEntry) -> ArtifactLedgerEntry:
        with self._lock, self.transaction():
            return self.artifacts.put(entry)

    def get_artifact(self, artifact_id: str) -> ArtifactLedgerEntry | None:
        with self._lock:
            return self.artifacts.get(artifact_id)

    def update_artifact(
        self,
        entry: ArtifactLedgerEntry,
        *,
        expected_status: ArtifactStatus,
        expected_revision: int,
    ) -> ArtifactLedgerEntry:
        with self._lock, self.transaction():
            return self.artifacts.update(
                entry,
                expected_status=expected_status,
                expected_revision=expected_revision,
            )

    def list_evidence(self, ref: BuildResultRef, request: PageRequest = PageRequest()) -> Page[BilingualEvidence]:
        self._require_build_ref(ref)
        return self._page_build("build_evidence", ref, request, BilingualEvidence)

    def list_candidates(self, ref: BuildResultRef, request: PageRequest = PageRequest()) -> Page[TermCandidate]:
        self._require_build_ref(ref)
        return self._page_build("build_candidates", ref, request, TermCandidate)

    def list_conflicts(
        self, ref: BuildResultRef, request: PageRequest = PageRequest(), *, filters: ConflictFilter = ConflictFilter()
    ) -> Page[ConflictGroup]:
        self._require_build_ref(ref)
        with self._lock:
            return conflict_page(self._connection, ref, request, filters)

    def list_review_conflicts(
        self, ref: BuildResultRef, request: PageRequest = PageRequest(), *, filters: ConflictFilter = ConflictFilter()
    ) -> Page[ConflictGroup]:
        return self.conflict_reads.page(ref, request, filters)

    def list_terms(self, ref: TerminologyVersionRef, request: PageRequest = PageRequest()) -> Page[TermDecision]:
        with self._lock:
            return self._versions.list_terms(ref, request)

    def list_manual_actions(self, ref: DraftRef, request: PageRequest = PageRequest()) -> Page[ManualAction]:
        with self._lock:
            return self._drafts.list_actions(ref, request)

    def list_draft_terms(self, ref: DraftRef, request: PageRequest = PageRequest()) -> Page[TermDecision]:
        with self._lock:
            return self._drafts.list_terms(ref, request)

    def list_report_terms(
        self, ref: TerminologyReportSnapshotRef, request: PageRequest = PageRequest()
    ) -> Page[TermDecision]:
        with self._lock:
            return self.report_snapshots.list_report_terms(ref, request)

    def list_report_conflicts(
        self, ref: TerminologyReportSnapshotRef, request: PageRequest = PageRequest()
    ) -> Page[ConflictGroup]:
        with self._lock:
            return self.report_snapshots.list_report_conflicts(ref, request)

    def list_report_manual(
        self, ref: TerminologyReportSnapshotRef, request: PageRequest = PageRequest()
    ) -> Page[ManualAction]:
        with self._lock:
            return self.report_snapshots.list_report_manual(ref, request)

    def list_versions(
        self,
        project_id: str,
        variant_id: str,
        request: PageRequest = PageRequest(),
    ) -> Page[TerminologyVersionRef]:
        with self._lock:
            return self._versions.list_versions(project_id, variant_id, request)

    def _page_build(self, table: str, ref: BuildResultRef, request: PageRequest, expected_type: type[Any]) -> Page[Any]:
        with self._lock:
            return keyset_page(
                self._connection,
                table=table,
                owner_column="build_key",
                owner_value=ref.build_key,
                snapshot_digest=ref.content_digest,
                request=request,
                decode=lambda payload: self._decode(payload, expected_type),
            )

    def _require_build_ref(self, ref: BuildResultRef) -> None:
        with self._lock:
            row = self._connection.execute(
                "SELECT content_digest, project_id FROM builds WHERE build_key = ?",
                (ref.build_key,),
            ).fetchone()
            if row is None or str(row["content_digest"]) != ref.content_digest:
                raise TerminologyNotFoundError("build result was not found")
            self._require_project(str(row["project_id"]))

    def _decode(self, payload: str, expected_type: type[Any]) -> Any:
        try:
            return loads(payload, expected_type)
        except ValueError as exc:
            self._mark_corrupt("invalid canonical payload", cause=exc)

    def _mark_corrupt(self, diagnostic: str, *, cause: BaseException | None = None) -> None:
        self.storage_state = replace(
            self.storage_state,
            mode=StorageMode.READ_ONLY,
            integrity_ok=False,
            diagnostic=diagnostic,
        )
        self._connection.execute("PRAGMA query_only = ON")
        error = TerminologyStorageError("terminology payload is corrupt", self.storage_state)
        if cause is None:
            raise error
        raise error from cause

    def _ensure_writable(self) -> None:
        if self.storage_state.mode is StorageMode.READ_ONLY:
            raise TerminologyStorageReadOnlyError("terminology repository is read-only", self.storage_state)

    def _require_project(self, project_id: str) -> None:
        if project_id != self.project_id:
            raise RepositoryConflictError("terminology object belongs to another Project database")


__all__ = ["SqliteTerminologyRepository", "SqliteTerminologyTransaction"]
