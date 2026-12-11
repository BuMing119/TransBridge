# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Immutable build inputs, canonical ordering and the existing build-key encoding."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import hashlib
import json
import re
from typing import Any

from transbridge.application.io import FormatCapabilitySnapshot, ParseResult, SourceSnapshot
from transbridge.application.projects.source_registry import (
    SourceRegistration,
    SourceRelation,
)
from transbridge.persistence.v2.models import ProjectDto
from transbridge.persistence.v2.variant import VariantSnapshot

from .extraction_execution import PreparedExtractionPort

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class TerminologyBaseline:
    effective_version_id: str | None = None
    effective_content_digest: str = hashlib.sha256(b"").hexdigest()
    draft_id: str = "no-draft"
    draft_base_version_id: str | None = None
    draft_base_content_digest: str = hashlib.sha256(b"").hexdigest()
    draft_revision: int = 0
    decision_digest: str = hashlib.sha256(b"[]").hexdigest()

    def __post_init__(self) -> None:
        if not self.draft_id.strip():
            raise ValueError("draft identity must be explicit")
        if self.draft_revision < 0:
            raise ValueError("draft revision must not be negative")
        for value, label in (
            (self.effective_content_digest, "effective content digest"),
            (self.draft_base_content_digest, "draft base content digest"),
            (self.decision_digest, "decision digest"),
        ):
            if not _SHA256.fullmatch(value):
                raise ValueError(f"{label} must be a lowercase SHA-256 digest")


@dataclass(frozen=True, slots=True)
class ProjectVariantCapture:
    """One Project/Variant clone produced under a lifecycle/repository lock."""

    project: ProjectDto
    variant: VariantSnapshot

    def __post_init__(self) -> None:
        project_id = self.project.envelope.identity
        if self.variant.ref.project_id.value != project_id:
            raise ValueError("captured Variant belongs to a different Project")
        active_id = self.project.envelope.data.get("active_variant_id")
        if active_id != self.variant.ref.identity.value:
            raise ValueError("captured Variant is not the Project's active Variant")


@dataclass(frozen=True, slots=True)
class SourceLease:
    source_id: str
    snapshot: SourceSnapshot
    actual_fingerprint: str
    saved_result: ParseResult | None = None
    source_artifact_id: str | None = None

    def __post_init__(self) -> None:
        if not self.source_id.strip():
            raise ValueError("source lease requires a source identity")
        if self.snapshot.sha256 != self.actual_fingerprint or not _SHA256.fullmatch(self.actual_fingerprint):
            raise ValueError("source lease fingerprint does not match its immutable snapshot")


@dataclass(frozen=True, slots=True)
class CapturedSource:
    registration: SourceRegistration
    lease: SourceLease
    adapter_id: str
    adapter_version: str
    capability: FormatCapabilitySnapshot
    parse_options: tuple[tuple[str, Any], ...]

    def __post_init__(self) -> None:
        if self.registration.source_id != self.lease.source_id:
            raise ValueError("captured source registration and lease identities differ")
        if self.capability.format_id is not self.registration.format_id:
            raise ValueError("captured source adapter capability has a different format")
        options = tuple(sorted(self.parse_options))
        json.dumps(dict(options), ensure_ascii=False, allow_nan=False, sort_keys=True)
        object.__setattr__(self, "parse_options", options)

    def canonical_payload(self) -> dict[str, Any]:
        return {
            "source_id": self.registration.source_id,
            "format_id": self.registration.format_id.value,
            "actual_fingerprint": self.lease.actual_fingerprint,
            "adapter_id": self.adapter_id,
            "adapter_version": self.adapter_version,
            "parse_options": dict(self.parse_options),
        }


@dataclass(frozen=True, slots=True)
class BuildInputSnapshot:
    project_id: str
    project_revision: int
    variant_id: str
    variant_revision: int
    variant_snapshot: VariantSnapshot
    variant_content_digest: str
    sources: tuple[CapturedSource, ...]
    relations: tuple[SourceRelation, ...]
    config_digest: str
    effective_version_id: str | None
    draft_id: str
    draft_base_version_id: str | None
    draft_revision: int
    decision_digest: str
    effective_content_digest: str = hashlib.sha256(b"").hexdigest()
    draft_base_content_digest: str = hashlib.sha256(b"").hexdigest()
    extraction: PreparedExtractionPort | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.project_revision < 0 or self.variant_revision < 0 or self.draft_revision < 0:
            raise ValueError("captured revisions must not be negative")
        for value, label in (
            (self.variant_content_digest, "variant content digest"),
            (self.config_digest, "configuration digest"),
            (self.decision_digest, "decision digest"),
            (self.effective_content_digest, "effective content digest"),
            (self.draft_base_content_digest, "draft base content digest"),
        ):
            if not _SHA256.fullmatch(value):
                raise ValueError(f"{label} must be a lowercase SHA-256 digest")
        if self.variant_snapshot.ref.project_id.value != self.project_id:
            raise ValueError("BuildInputSnapshot Variant belongs to a different Project")
        if self.variant_snapshot.ref.identity.value != self.variant_id:
            raise ValueError("BuildInputSnapshot Variant identity mismatch")
        sources = tuple(sorted(self.sources, key=lambda item: item.registration.source_id))
        relations = tuple(sorted(self.relations, key=lambda item: item.relation_id))
        object.__setattr__(self, "sources", sources)
        object.__setattr__(self, "relations", relations)

    def canonical_payload(self) -> dict[str, Any]:
        """Return the stable business payload consumed by build-key identity."""

        return {
            "schema": "terminology-build-input-v1",
            "project_id": self.project_id,
            "project_revision": self.project_revision,
            "variant_id": self.variant_id,
            "variant_revision": self.variant_revision,
            "variant_content_digest": self.variant_content_digest,
            "sources": [item.canonical_payload() for item in self.sources],
            "relations": [item.to_dict() for item in self.relations],
            "config_digest": self.config_digest,
            "effective_version_id": self.effective_version_id,
            "effective_content_digest": self.effective_content_digest,
            "draft": {
                "draft_id": self.draft_id,
                "base_version_id": self.draft_base_version_id,
                "base_content_digest": self.draft_base_content_digest,
                "revision": self.draft_revision,
                "decision_digest": self.decision_digest,
            },
        }


def variant_content_digest(snapshot: VariantSnapshot) -> str:
    data = snapshot.to_dto().envelope.data
    return canonical_input_digest({
        "source_fingerprints": [item.to_dict() for item in snapshot.source_fingerprints],
        "entries": [item.to_dict() for item in snapshot.entries],
        "label_library": data["label_library"],
    })


def canonical_input_digest(value: Mapping[str, Any]) -> str:
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()
