# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reviewed terminology drafts, canonical changes, and published version membership."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from .build_models import BuildCompleteness
from .references import (
    BuildResultRef,
    ChangeLogDocumentRef,
    DraftRef,
    TerminologyVersionRef,
    nonnegative_revision,
    required_text,
)
from .term_facts import ConflictGroup, ConflictStatus, DecisionStatus, ManualAction, TermDecision


@dataclass(frozen=True, slots=True)
class TerminologyDraft:
    ref: DraftRef
    decisions: tuple[TermDecision, ...] = ()
    actions: tuple[ManualAction, ...] = ()
    conflict_resolutions: tuple[ConflictGroup, ...] = ()

    def __post_init__(self) -> None:
        decisions = tuple(sorted(self.decisions, key=lambda item: item.term_id))
        actions = tuple(sorted(self.actions, key=lambda item: item.action_id))
        if len({item.term_id for item in decisions}) != len(decisions):
            raise ValueError("draft decisions must have unique term IDs")
        if len({item.action_id for item in actions}) != len(actions):
            raise ValueError("draft actions must have unique action IDs")
        conflict_resolutions = tuple(sorted(self.conflict_resolutions, key=lambda item: item.conflict_group_id))
        if any(item.status is ConflictStatus.UNRESOLVED for item in conflict_resolutions):
            raise ValueError("draft conflict resolutions must have a resolved status")
        if len({item.conflict_group_id for item in conflict_resolutions}) != len(conflict_resolutions):
            raise ValueError("draft conflict resolutions must have unique conflict group IDs")
        object.__setattr__(self, "decisions", decisions)
        object.__setattr__(self, "actions", actions)
        object.__setattr__(self, "conflict_resolutions", conflict_resolutions)


class ChangeType(StrEnum):
    ADDED = "added"
    SUPPRESSED = "suppressed"
    TRANSLATION_CHANGED = "translation_changed"
    ORIGINAL_REPLACED = "original_replaced"
    SCOPE_CHANGED = "scope_changed"
    ATTRIBUTES_CHANGED = "attributes_changed"
    CONFLICT_STATUS_CHANGED = "conflict_status_changed"
    REENABLED = "reenabled"
    EVIDENCE_ONLY = "evidence_only"


@dataclass(frozen=True, slots=True)
class CanonicalChange:
    change_id: str
    change_type: ChangeType
    term_id: str
    before_digest: str | None
    after_digest: str | None
    manual: bool = False
    before: TermDecision | None = None
    after: TermDecision | None = None
    details: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "change_id", required_text(self.change_id, "change ID"))
        object.__setattr__(self, "term_id", required_text(self.term_id, "term ID"))
        object.__setattr__(self, "change_type", ChangeType(self.change_type))
        details = tuple(sorted((required_text(key, "detail key"), str(value)) for key, value in self.details))
        if len({key for key, _ in details}) != len(details):
            raise ValueError("canonical change detail keys must be unique")
        object.__setattr__(self, "details", details)


@dataclass(frozen=True, slots=True)
class CanonicalDiff:
    parent_version_id: str | None
    target_version_id: str
    content_digest: str
    changes: tuple[CanonicalChange, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "target_version_id", required_text(self.target_version_id, "target version ID"))
        object.__setattr__(self, "content_digest", required_text(self.content_digest, "content digest"))
        if self.parent_version_id is not None:
            object.__setattr__(self, "parent_version_id", required_text(self.parent_version_id, "parent version ID"))
        changes = tuple(sorted(self.changes, key=lambda item: item.change_id))
        if len({item.change_id for item in changes}) != len(changes):
            raise ValueError("canonical changes must have unique IDs")
        object.__setattr__(self, "changes", changes)


@dataclass(frozen=True, slots=True)
class TerminologyVersion:
    ref: TerminologyVersionRef
    parent_version_id: str | None
    build_ref: BuildResultRef
    project_revision: int
    variant_revision: int
    completeness: BuildCompleteness
    published_at: str
    decisions: tuple[TermDecision, ...]
    canonical_diff: CanonicalDiff
    changelog_ref: ChangeLogDocumentRef | None = None
    conflicts: tuple[ConflictGroup, ...] = ()
    manual_actions: tuple[ManualAction, ...] = ()

    def __post_init__(self) -> None:
        nonnegative_revision(self.project_revision, "project revision")
        nonnegative_revision(self.variant_revision, "variant revision")
        object.__setattr__(self, "published_at", required_text(self.published_at, "published at"))
        object.__setattr__(self, "completeness", BuildCompleteness(self.completeness))
        if self.parent_version_id is not None:
            object.__setattr__(self, "parent_version_id", required_text(self.parent_version_id, "parent version ID"))
        if self.parent_version_id != self.canonical_diff.parent_version_id:
            raise ValueError("version parent and canonical diff parent must match")
        if self.ref.version_id != self.canonical_diff.target_version_id:
            raise ValueError("version and canonical diff target must match")
        decisions = tuple(sorted(self.decisions, key=lambda item: item.term_id))
        if any(item.project_id != self.ref.project_id or item.variant_id != self.ref.variant_id for item in decisions):
            raise ValueError("version decisions must belong to its Project/Variant line")
        if any(
            not item.suppressed and item.status not in {DecisionStatus.ADOPTED, DecisionStatus.MANUAL_CONFIRMED}
            for item in decisions
        ):
            raise ValueError("a version can only contain effective or explicitly suppressed decisions")
        object.__setattr__(self, "decisions", decisions)
        object.__setattr__(self, "conflicts", tuple(sorted(self.conflicts, key=lambda item: item.conflict_group_id)))
        object.__setattr__(self, "manual_actions", tuple(sorted(self.manual_actions, key=lambda item: item.action_id)))
