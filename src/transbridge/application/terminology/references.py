# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Validated identities for immutable builds, drafts, versions, reports, and changelogs."""

from __future__ import annotations

from dataclasses import dataclass


def required_text(value: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must not be empty")
    return value.strip()


def nonnegative_revision(value: int, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label} must be a non-negative integer")
    return value


@dataclass(frozen=True, order=True, slots=True)
class BuildResultRef:
    build_key: str
    content_digest: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "build_key", required_text(self.build_key, "build key"))
        object.__setattr__(self, "content_digest", required_text(self.content_digest, "content digest"))


@dataclass(frozen=True, order=True, slots=True)
class DraftRef:
    draft_id: str
    project_id: str
    variant_id: str
    base_version_id: str | None
    base_content_digest: str
    revision: int
    decision_set_digest: str

    def __post_init__(self) -> None:
        for name in ("draft_id", "project_id", "variant_id", "base_content_digest", "decision_set_digest"):
            object.__setattr__(self, name, required_text(getattr(self, name), name.replace("_", " ")))
        if self.base_version_id is not None:
            object.__setattr__(self, "base_version_id", required_text(self.base_version_id, "base version ID"))
        nonnegative_revision(self.revision, "draft revision")

    @property
    def cache_identity(self) -> tuple[str, str | None, str, int, str]:
        return (
            self.draft_id,
            self.base_version_id,
            self.base_content_digest,
            self.revision,
            self.decision_set_digest,
        )


@dataclass(frozen=True, order=True, slots=True)
class TerminologyVersionRef:
    version_id: str
    project_id: str
    variant_id: str
    content_digest: str

    def __post_init__(self) -> None:
        for name in ("version_id", "project_id", "variant_id", "content_digest"):
            object.__setattr__(self, name, required_text(getattr(self, name), name.replace("_", " ")))


@dataclass(frozen=True, order=True, slots=True)
class TerminologyReportSnapshotRef:
    snapshot_id: str
    content_digest: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "snapshot_id", required_text(self.snapshot_id, "snapshot ID"))
        object.__setattr__(self, "content_digest", required_text(self.content_digest, "content digest"))


@dataclass(frozen=True, order=True, slots=True)
class ChangeLogDocumentRef:
    document_id: str
    content_digest: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "document_id", required_text(self.document_id, "document ID"))
        object.__setattr__(self, "content_digest", required_text(self.content_digest, "content digest"))
