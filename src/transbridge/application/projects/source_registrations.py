# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Source identities, immutable registrations and validated relationship graphs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
import hashlib
import json
import os
import re
from typing import Any

from transbridge.application.io import FormatId

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class SourceKind(StrEnum):
    PLUGIN = "plugin"
    TRANSLATION = "translation"
    LOCALIZED_STRINGS = "localized_strings"
    BILINGUAL = "bilingual"
    OTHER = "other"


class BilingualCapability(StrEnum):
    NONE = "none"
    SELF_CONTAINED = "self_contained"
    REQUIRES_RELATION = "requires_relation"


class SourceRelationKind(StrEnum):
    TRANSLATION_FOR = "translation_for"
    LOCALIZED_MEMBER_OF = "localized_member_of"


@dataclass(frozen=True, order=True, slots=True)
class SourceRegistration:
    source_id: str
    enabled: bool
    format_id: FormatId
    location: str
    kind: SourceKind
    bilingual_capability: BilingualCapability
    fingerprint: str | None = None
    display_name: str | None = None
    plugin_scope: str | None = None
    format_options: tuple[tuple[str, Any], ...] = ()
    legacy: tuple[tuple[str, Any], ...] = ()
    source_artifact_id: str | None = None
    content_state: str | None = None

    def __post_init__(self) -> None:
        if not _valid_id(self.source_id):
            raise ValueError("source_id must be a canonical path-independent identifier")
        if not isinstance(self.enabled, bool):
            raise TypeError("source enabled state must be boolean")
        try:
            format_id = self.format_id if isinstance(self.format_id, FormatId) else FormatId(self.format_id)
            kind = self.kind if isinstance(self.kind, SourceKind) else SourceKind(self.kind)
            bilingual = (
                self.bilingual_capability
                if isinstance(self.bilingual_capability, BilingualCapability)
                else BilingualCapability(self.bilingual_capability)
            )
        except ValueError as exc:
            raise ValueError("source registration contains an unsupported enum value") from exc
        location = self.location or ""
        if self.fingerprint is not None and not _SHA256.fullmatch(self.fingerprint):
            raise ValueError("source fingerprint must be a lowercase SHA-256 digest")
        if self.source_artifact_id is not None and not _SHA256.fullmatch(self.source_artifact_id):
            raise ValueError("source artifact identifier must be a lowercase SHA-256 digest")
        content_state = self.content_state or ("captured" if self.source_artifact_id is not None else "missing")
        if content_state not in {"captured", "missing", "translation"} or (content_state == "captured") != (
            self.source_artifact_id is not None
        ):
            raise ValueError("source content state must agree with its persisted artifact reference")
        object.__setattr__(self, "content_state", content_state)
        options = _canonical_items(self.format_options, "format option")
        legacy = _canonical_items(self.legacy, "legacy field")
        display_name = _optional_text(self.display_name, "display_name")
        plugin_scope = _optional_text(self.plugin_scope, "plugin_scope")
        object.__setattr__(self, "format_id", format_id)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "bilingual_capability", bilingual)
        object.__setattr__(self, "location", location)
        object.__setattr__(self, "display_name", display_name)
        object.__setattr__(self, "plugin_scope", plugin_scope)
        object.__setattr__(self, "format_options", options)
        object.__setattr__(self, "legacy", legacy)

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "source_id": self.source_id,
            "enabled": self.enabled,
            "format_id": self.format_id.value,
            "location": self.location,
            "kind": self.kind.value,
            "bilingual_capability": self.bilingual_capability.value,
            "format_options": dict(self.format_options),
            "content_state": self.content_state,
        }
        for key, value in (
            ("fingerprint", self.fingerprint),
            ("display_name", self.display_name),
            ("plugin_scope", self.plugin_scope),
            ("source_artifact_id", self.source_artifact_id),
        ):
            if value is not None:
                result[key] = value
        if self.legacy:
            result["legacy"] = dict(self.legacy)
        return result

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> SourceRegistration:
        return cls(
            source_id=str(value["source_id"]),
            enabled=value.get("enabled", True),
            format_id=FormatId(str(value["format_id"])),
            location=str(value.get("location") or ""),
            kind=SourceKind(str(value["kind"])),
            bilingual_capability=BilingualCapability(str(value["bilingual_capability"])),
            fingerprint=value.get("fingerprint"),
            display_name=value.get("display_name"),
            plugin_scope=value.get("plugin_scope"),
            format_options=tuple((value.get("format_options") or {}).items()),
            legacy=tuple((value.get("legacy") or {}).items()),
            source_artifact_id=value.get("source_artifact_id"),
            content_state=value["content_state"],
        )


@dataclass(frozen=True, order=True, slots=True)
class SourceRelation:
    relation_id: str
    kind: SourceRelationKind
    from_source_id: str
    to_source_id: str
    alignment_policy: str = "entry_key"
    alignment_version: str = "1"
    folded_into_baseline: bool = False

    def __post_init__(self) -> None:
        if not _valid_id(self.relation_id):
            raise ValueError("relation_id must be a canonical path-independent identifier")
        if not _valid_id(self.from_source_id) or not _valid_id(self.to_source_id):
            raise ValueError("source relation references must use canonical source identifiers")
        if self.from_source_id == self.to_source_id:
            raise ValueError("source relations must not be self-referential")
        kind = self.kind if isinstance(self.kind, SourceRelationKind) else SourceRelationKind(self.kind)
        policy = _required_text(self.alignment_policy, "alignment_policy")
        version = _required_text(self.alignment_version, "alignment_version")
        if not isinstance(self.folded_into_baseline, bool):
            raise TypeError("source relation folded_into_baseline must be boolean")
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "alignment_policy", policy)
        object.__setattr__(self, "alignment_version", version)

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "relation_id": self.relation_id,
            "kind": self.kind.value,
            "from_source_id": self.from_source_id,
            "to_source_id": self.to_source_id,
            "alignment_policy": self.alignment_policy,
            "alignment_version": self.alignment_version,
        }
        if self.folded_into_baseline:
            result["folded_into_baseline"] = True
        return result

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> SourceRelation:
        return cls(
            relation_id=str(value["relation_id"]),
            kind=SourceRelationKind(str(value["kind"])),
            from_source_id=str(value["from_source_id"]),
            to_source_id=str(value["to_source_id"]),
            alignment_policy=str(value["alignment_policy"]),
            alignment_version=str(value["alignment_version"]),
            folded_into_baseline=value.get("folded_into_baseline", False),
        )


@dataclass(frozen=True, slots=True)
class SourceRegistrySnapshot:
    sources: tuple[SourceRegistration, ...]
    relations: tuple[SourceRelation, ...] = ()
    diagnostics: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        sources = tuple(sorted(self.sources, key=lambda item: item.source_id))
        relations = tuple(sorted(self.relations, key=lambda item: item.relation_id))
        source_ids = [item.source_id for item in sources]
        relation_ids = [item.relation_id for item in relations]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("Project source identifiers must be unique")
        if len(relation_ids) != len(set(relation_ids)):
            raise ValueError("Project source relation identifiers must be unique")
        known = set(source_ids)
        edges: set[tuple[str, str, SourceRelationKind]] = set()
        for relation in relations:
            if relation.from_source_id not in known or relation.to_source_id not in known:
                raise ValueError("Project source relation contains a dangling reference")
            edge = (relation.from_source_id, relation.to_source_id, relation.kind)
            if edge in edges:
                raise ValueError("Project source relations must not duplicate an edge")
            edges.add(edge)
        _reject_cycles(relations)
        object.__setattr__(self, "sources", sources)
        object.__setattr__(self, "relations", relations)
        object.__setattr__(self, "diagnostics", tuple(sorted(self.diagnostics)))

    def to_project_data(self) -> dict[str, Any]:
        return {
            "sources": [item.to_dict() for item in self.sources],
            "source_relations": [item.to_dict() for item in self.relations],
            "source_registry_diagnostics": [
                {"code": code, "source_id": source_id} for code, source_id in self.diagnostics
            ],
        }

    @classmethod
    def from_project_data(cls, data: Mapping[str, Any]) -> SourceRegistrySnapshot:
        diagnostics = tuple(
            (str(item["code"]), str(item.get("source_id", ""))) for item in data.get("source_registry_diagnostics", ())
        )
        return cls(
            tuple(SourceRegistration.from_dict(item) for item in data.get("sources", ())),
            tuple(SourceRelation.from_dict(item) for item in data.get("source_relations", ())),
            diagnostics,
        )


def stable_source_id(project_id: str, location: str, format_id: FormatId, *, index: int = 0) -> str:
    payload = {"project_id": project_id, "location": normalize_source_location(location), "format_id": format_id.value}
    # Index is only a deterministic collision disambiguator for malformed legacy arrays.
    if index:
        payload["legacy_index"] = index
    return f"src-{_digest(payload)[:24]}"


def stable_relation_id(kind: SourceRelationKind, from_source_id: str, to_source_id: str) -> str:
    return f"rel-{_digest({'kind': kind.value, 'from': from_source_id, 'to': to_source_id})[:24]}"


def normalize_source_location(value: str) -> str:
    location = _required_text(value, "location")
    if "\x00" in location:
        raise ValueError("source location contains a NUL character")
    if "://" in location:
        return location
    return os.path.normpath(os.path.abspath(location))


def _reject_cycles(relations: tuple[SourceRelation, ...]) -> None:
    graph: dict[str, set[str]] = {}
    for relation in relations:
        graph.setdefault(relation.from_source_id, set()).add(relation.to_source_id)
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visiting:
            raise ValueError("Project source relation graph must be acyclic")
        if node in visited:
            return
        visiting.add(node)
        for target in graph.get(node, ()):
            visit(target)
        visiting.remove(node)
        visited.add(node)

    for source_id in graph:
        visit(source_id)


def _canonical_items(values: tuple[tuple[str, Any], ...], label: str) -> tuple[tuple[str, Any], ...]:
    if any(not isinstance(key, str) or not key.strip() for key, _ in values):
        raise ValueError(f"{label} keys must be non-empty strings")
    if len({key for key, _ in values}) != len(values):
        raise ValueError(f"{label} keys must be unique")
    ordered = tuple(sorted(values))
    json.dumps(dict(ordered), ensure_ascii=False, allow_nan=False, sort_keys=True)
    return ordered


def _valid_id(value: str) -> bool:
    return (
        isinstance(value, str) and bool(_ID.fullmatch(value)) and value not in {".", ".."} and not value.endswith(".")
    )


def _required_text(value: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must not be empty")
    return value.strip()


def _optional_text(value: str | None, label: str) -> str | None:
    if value is None:
        return None
    return _required_text(value, label)


def descriptor_source_id(project_id: str, descriptor: Mapping[str, Any]) -> str:
    """Fallback ID for legacy descriptors without a location."""
    return f"src-{_digest({'project': project_id, 'source': dict(descriptor)})[:24]}"


def _digest(value: Mapping[str, Any]) -> str:
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()
