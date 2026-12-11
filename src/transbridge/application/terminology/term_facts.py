# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Term scope, bilingual evidence, conflicts, decisions, and reviewed actions."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Self

from .references import required_text


def sorted_unique_ids(values: tuple[str, ...], label: str, *, allow_empty: bool = True) -> tuple[str, ...]:
    normalized = tuple(sorted(required_text(value, label) for value in values))
    if not allow_empty and not normalized:
        raise ValueError(f"{label} must not be empty")
    if len(set(normalized)) != len(normalized):
        raise ValueError(f"{label} must be unique")
    return normalized


class ScopeKind(StrEnum):
    PROJECT = "project"
    PLUGIN = "plugin"


@dataclass(frozen=True, order=True, slots=True)
class TermScope:
    kind: ScopeKind = ScopeKind.PROJECT
    plugin_id: str | None = None

    def __post_init__(self) -> None:
        kind = ScopeKind(self.kind)
        plugin_id = None if self.plugin_id is None else required_text(self.plugin_id, "plugin ID")
        if kind is ScopeKind.PLUGIN and plugin_id is None:
            raise ValueError("plugin scope requires a plugin ID")
        if kind is ScopeKind.PROJECT and plugin_id is not None:
            raise ValueError("project scope cannot carry a plugin ID")
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "plugin_id", plugin_id)

    @classmethod
    def project(cls) -> Self:
        return cls()

    @classmethod
    def plugin(cls, plugin_id: str) -> Self:
        return cls(ScopeKind.PLUGIN, plugin_id)

    @property
    def canonical_key(self) -> str:
        return self.kind.value if self.plugin_id is None else f"{self.kind.value}:{self.plugin_id}"


class ExtractionMethod(StrEnum):
    DETERMINISTIC_NAME = "deterministic_name"
    LLM_TEXT = "llm_text"
    MANUAL = "manual"


class ConflictRisk(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ConflictStatus(StrEnum):
    UNRESOLVED = "unresolved"
    EQUIVALENT = "equivalent"
    UNIFIED = "unified"
    PLUGIN_EXCEPTION = "plugin_exception"
    IGNORED = "ignored"


class DecisionStatus(StrEnum):
    ADOPTED = "adopted"
    MANUAL_CONFIRMED = "manual_confirmed"
    REVIEW_REQUIRED = "review_required"
    UNRESOLVED = "unresolved"


class ManualActionType(StrEnum):
    ADD = "add"
    CHANGE_TRANSLATION = "change_translation"
    REPLACE_ORIGINAL = "replace_original"
    CHANGE_SCOPE = "change_scope"
    CHANGE_ATTRIBUTES = "change_attributes"
    RESOLVE_CONFLICT = "resolve_conflict"
    IGNORE_CONFLICT = "ignore_conflict"
    UNDO_CONFLICT = "undo_conflict"
    SUPPRESS = "suppress"
    REENABLE = "reenable"


@dataclass(frozen=True, slots=True)
class BilingualEvidence:
    evidence_id: str
    project_id: str
    variant_id: str
    source_chain: tuple[str, ...]
    namespace: str
    entry_key: str
    original: str
    translation: str
    source_format: str
    source_fingerprint: str
    context: str = ""
    stage: str = ""
    plugin_scope: str | None = None
    from_current_variant: bool = True

    def __post_init__(self) -> None:
        for name in (
            "evidence_id",
            "project_id",
            "variant_id",
            "namespace",
            "entry_key",
            "original",
            "translation",
            "source_format",
            "source_fingerprint",
        ):
            object.__setattr__(self, name, required_text(getattr(self, name), name.replace("_", " ")))
        object.__setattr__(
            self, "source_chain", sorted_unique_ids(self.source_chain, "source chain", allow_empty=False)
        )
        if self.plugin_scope is not None:
            object.__setattr__(self, "plugin_scope", required_text(self.plugin_scope, "plugin scope"))


@dataclass(frozen=True, slots=True)
class TermCandidate:
    candidate_id: str
    original: str
    translation: str
    normalized_original: str
    normalized_translation: str
    evidence_ids: tuple[str, ...]
    scope: TermScope
    extraction_method: ExtractionMethod
    algorithm_version: str

    def __post_init__(self) -> None:
        for name in (
            "candidate_id",
            "original",
            "translation",
            "normalized_original",
            "normalized_translation",
            "algorithm_version",
        ):
            object.__setattr__(self, name, required_text(getattr(self, name), name.replace("_", " ")))
        object.__setattr__(self, "evidence_ids", sorted_unique_ids(self.evidence_ids, "evidence ID", allow_empty=False))
        object.__setattr__(self, "extraction_method", ExtractionMethod(self.extraction_method))


@dataclass(frozen=True, slots=True)
class ConflictVariant:
    normalized_translation: str
    candidate_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "normalized_translation", required_text(self.normalized_translation, "translation"))
        object.__setattr__(
            self, "candidate_ids", sorted_unique_ids(self.candidate_ids, "candidate ID", allow_empty=False)
        )
        object.__setattr__(self, "evidence_ids", sorted_unique_ids(self.evidence_ids, "evidence ID", allow_empty=False))


@dataclass(frozen=True, slots=True)
class ConflictGroup:
    conflict_group_id: str
    project_id: str
    variant_id: str
    normalized_original: str
    variants: tuple[ConflictVariant, ...]
    risk: ConflictRisk = ConflictRisk.MEDIUM
    status: ConflictStatus = ConflictStatus.UNRESOLVED
    recommended_translation: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        for name in ("conflict_group_id", "project_id", "variant_id", "normalized_original"):
            object.__setattr__(self, name, required_text(getattr(self, name), name.replace("_", " ")))
        variants = tuple(sorted(self.variants, key=lambda item: item.normalized_translation))
        if len(variants) < 2 or len({item.normalized_translation for item in variants}) != len(variants):
            raise ValueError("a conflict group requires at least two distinct translations")
        object.__setattr__(self, "variants", variants)
        object.__setattr__(self, "risk", ConflictRisk(self.risk))
        object.__setattr__(self, "status", ConflictStatus(self.status))
        if self.status is ConflictStatus.UNIFIED and not self.recommended_translation:
            raise ValueError("a unified conflict requires a recommended translation")
        if self.status is ConflictStatus.EQUIVALENT and (
            self.recommended_translation not in {item.normalized_translation for item in variants}
            or not self.notes.strip()
        ):
            raise ValueError("equivalent terminology requires an existing representative translation and a reason")


@dataclass(frozen=True, slots=True)
class TermDecision:
    term_id: str
    project_id: str
    variant_id: str
    original: str
    normalized_original: str
    translation: str
    scope: TermScope = TermScope()
    status: DecisionStatus = DecisionStatus.REVIEW_REQUIRED
    suppressed: bool = False
    variants: tuple[str, ...] = ()
    notes: str = ""
    replacement_of: str | None = None
    evidence_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("term_id", "project_id", "variant_id", "original", "normalized_original"):
            object.__setattr__(self, name, required_text(getattr(self, name), name.replace("_", " ")))
        if not self.suppressed:
            object.__setattr__(self, "translation", required_text(self.translation, "translation"))
        object.__setattr__(self, "status", DecisionStatus(self.status))
        object.__setattr__(self, "variants", sorted_unique_ids(self.variants, "variant"))
        object.__setattr__(self, "evidence_ids", sorted_unique_ids(self.evidence_ids, "evidence ID"))
        if self.replacement_of is not None:
            object.__setattr__(self, "replacement_of", required_text(self.replacement_of, "replacement term ID"))

    @property
    def is_effective(self) -> bool:
        return not self.suppressed and self.status in {DecisionStatus.ADOPTED, DecisionStatus.MANUAL_CONFIRMED}

    def require_effective(self) -> Self:
        if not self.is_effective:
            raise ValueError(
                "unresolved, review-required, or suppressed decisions cannot enter the effective projection"
            )
        return self


@dataclass(frozen=True, slots=True)
class ManualAction:
    action_id: str
    term_id: str
    action_type: ManualActionType
    actor: str
    occurred_at: str
    base_version_id: str | None
    before_digest: str | None
    after_digest: str | None
    reason: str | None = None
    replacement_term_id: str | None = None

    def __post_init__(self) -> None:
        for name in ("action_id", "term_id", "actor", "occurred_at"):
            object.__setattr__(self, name, required_text(getattr(self, name), name.replace("_", " ")))
        object.__setattr__(self, "action_type", ManualActionType(self.action_type))
        for name in ("base_version_id", "before_digest", "after_digest", "replacement_term_id"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, required_text(value, name.replace("_", " ")))
