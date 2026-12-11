# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Frozen report and changelog facts, section manifests, and delivered artifact identities."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from .publication_models import CanonicalChange
from .references import (
    BuildResultRef,
    ChangeLogDocumentRef,
    DraftRef,
    TerminologyReportSnapshotRef,
    TerminologyVersionRef,
    nonnegative_revision,
    required_text,
)
from .term_facts import ConflictGroup, ManualAction, TermDecision, sorted_unique_ids


def _manifest_sections(
    digest_items: tuple[tuple[str, str], ...], count_items: tuple[tuple[str, int], ...], kind: str
) -> tuple[tuple[tuple[str, str], ...], tuple[tuple[str, int], ...]]:
    digests = tuple(
        sorted(
            (required_text(key, "section name"), required_text(value, "section digest")) for key, value in digest_items
        )
    )
    counts = tuple(
        sorted(
            (required_text(key, "section name"), nonnegative_revision(value, "section count"))
            for key, value in count_items
        )
    )
    if len({key for key, _ in digests}) != len(digests) or len({key for key, _ in counts}) != len(counts):
        raise ValueError(f"{kind} manifest section names must be unique")
    if {key for key, _ in digests} != {key for key, _ in counts}:
        raise ValueError(f"{kind} manifest digest and count sections must match")
    return digests, counts


@dataclass(frozen=True, slots=True)
class TerminologyReportSnapshot:
    ref: TerminologyReportSnapshotRef
    build_ref: BuildResultRef
    draft_ref: DraftRef | None
    no_draft_identity: str | None
    terms: tuple[TermDecision, ...]
    conflicts: tuple[ConflictGroup, ...]
    manual_actions: tuple[ManualAction, ...]

    def __post_init__(self) -> None:
        if (self.draft_ref is None) == (self.no_draft_identity is None):
            raise ValueError("report snapshot requires exactly one draft or no-draft identity")
        if self.no_draft_identity is not None:
            object.__setattr__(self, "no_draft_identity", required_text(self.no_draft_identity, "no-draft identity"))
        object.__setattr__(self, "terms", tuple(sorted(self.terms, key=lambda item: item.term_id)))
        object.__setattr__(self, "conflicts", tuple(sorted(self.conflicts, key=lambda item: item.conflict_group_id)))
        object.__setattr__(self, "manual_actions", tuple(sorted(self.manual_actions, key=lambda item: item.action_id)))


@dataclass(frozen=True, slots=True)
class TerminologyReportSnapshotManifest:
    snapshot_ref: TerminologyReportSnapshotRef
    build_ref: BuildResultRef
    draft_identity: str
    section_digests: tuple[tuple[str, str], ...]
    section_counts: tuple[tuple[str, int], ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "draft_identity", required_text(self.draft_identity, "draft identity"))
        digests, counts = _manifest_sections(self.section_digests, self.section_counts, "report")
        object.__setattr__(self, "section_digests", digests)
        object.__setattr__(self, "section_counts", counts)

    def section_count(self, name: str) -> int:
        try:
            return dict(self.section_counts)[name]
        except KeyError as exc:
            raise KeyError(f"unknown report section: {name}") from exc


@dataclass(frozen=True, slots=True)
class ChangeLogDocument:
    ref: ChangeLogDocumentRef
    version_ref: TerminologyVersionRef
    locale: str
    schema_version: str
    template_digest: str
    user_messages: tuple[tuple[str, tuple[str, ...]], ...]
    changes: tuple[CanonicalChange, ...]
    diagnostics: tuple[str, ...] = ()
    conflict_group_ids: tuple[str, ...] = ()
    no_evidence_term_ids: tuple[str, ...] = ()
    manual_action_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("locale", "schema_version", "template_digest"):
            object.__setattr__(self, name, required_text(getattr(self, name), name.replace("_", " ")))
        messages = tuple(sorted(((required_text(key, "message key"), tuple(args))) for key, args in self.user_messages))
        object.__setattr__(self, "user_messages", messages)
        object.__setattr__(self, "changes", tuple(sorted(self.changes, key=lambda item: item.change_id)))
        object.__setattr__(self, "diagnostics", tuple(self.diagnostics))
        object.__setattr__(self, "conflict_group_ids", sorted_unique_ids(self.conflict_group_ids, "conflict group ID"))
        object.__setattr__(self, "no_evidence_term_ids", sorted_unique_ids(self.no_evidence_term_ids, "term ID"))
        object.__setattr__(self, "manual_action_ids", sorted_unique_ids(self.manual_action_ids, "manual action ID"))


@dataclass(frozen=True, slots=True)
class ChangeLogDocumentManifest:
    ref: ChangeLogDocumentRef
    version_ref: TerminologyVersionRef
    locale: str
    schema_version: str
    template_digest: str
    section_digests: tuple[tuple[str, str], ...]
    section_counts: tuple[tuple[str, int], ...]

    def __post_init__(self) -> None:
        for name in ("locale", "schema_version", "template_digest"):
            object.__setattr__(self, name, required_text(getattr(self, name), name.replace("_", " ")))
        digests, counts = _manifest_sections(self.section_digests, self.section_counts, "changelog")
        object.__setattr__(self, "section_digests", digests)
        object.__setattr__(self, "section_counts", counts)

    def section_digest(self, name: str) -> str:
        try:
            return dict(self.section_digests)[name]
        except KeyError as exc:
            raise KeyError(f"unknown changelog section: {name}") from exc

    def section_count(self, name: str) -> int:
        try:
            return dict(self.section_counts)[name]
        except KeyError as exc:
            raise KeyError(f"unknown changelog section: {name}") from exc


class ArtifactKind(StrEnum):
    QUALITY_EXCEL = "quality_excel"
    CHANGELOG_MARKDOWN = "changelog_markdown"
    CHANGELOG_EXCEL = "changelog_excel"


class ArtifactStatus(StrEnum):
    PENDING = "pending"
    RENDERING = "rendering"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ArtifactLedgerEntry:
    artifact_id: str
    owner_ref: str
    kind: ArtifactKind
    renderer_version: str
    content_digest: str
    target: str
    status: ArtifactStatus = ArtifactStatus.PENDING
    retry_count: int = 0
    diagnostic: str | None = None
    revision: int = 0

    def __post_init__(self) -> None:
        for name in ("artifact_id", "owner_ref", "renderer_version", "content_digest", "target"):
            object.__setattr__(self, name, required_text(getattr(self, name), name.replace("_", " ")))
        object.__setattr__(self, "kind", ArtifactKind(self.kind))
        object.__setattr__(self, "status", ArtifactStatus(self.status))
        nonnegative_revision(self.retry_count, "retry count")
        nonnegative_revision(self.revision, "artifact revision")
