# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reconstruct source links from pre-registry descriptors without guessing ambiguous parents."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
import os
from typing import Any

from transbridge.application.io import FormatId

from .source_registrations import (
    BilingualCapability,
    SourceKind,
    SourceRegistration,
    SourceRegistrySnapshot,
    SourceRelation,
    SourceRelationKind,
    descriptor_source_id,
    stable_relation_id,
    stable_source_id,
)


def migrate_legacy_source_registry(
    project_id: str,
    values: Iterable[Mapping[str, Any]],
) -> SourceRegistrySnapshot:
    """Map V2 source descriptors without using content fingerprints as identity."""

    registrations: list[SourceRegistration] = []
    roles: dict[str, str] = {}
    for value in values:
        location = str(value.get("location") or value.get("path") or "").strip()
        format_id = _legacy_format_id(value, location)
        role = str(value.get("role") or "").strip().lower()
        source_id = (
            stable_source_id(project_id, location, format_id) if location else descriptor_source_id(project_id, value)
        )
        kind, bilingual = _source_shape(format_id)
        legacy = {
            "role": role or None,
            "source_id": value.get("source_id"),
            "namespace": value.get("namespace") or value.get("key"),
            "path": value.get("path"),
        }
        registrations.append(
            SourceRegistration(
                source_id=source_id,
                enabled=bool(value.get("enabled", True)),
                format_id=format_id,
                location=location,
                kind=kind,
                bilingual_capability=bilingual,
                fingerprint=value.get("fingerprint"),
                display_name=value.get("display_name"),
                plugin_scope=value.get("plugin_scope"),
                format_options=tuple((value.get("format_options") or value.get("options") or {}).items()),
                legacy=tuple((key, item) for key, item in legacy.items() if item is not None),
                source_artifact_id=value.get("source_artifact_id"),
            )
        )
        if role:
            roles[source_id] = role

    primary = [item.source_id for item in registrations if roles.get(item.source_id) == "primary"]
    relations: list[SourceRelation] = []
    diagnostics: list[tuple[str, str]] = []
    for registration in registrations:
        if roles.get(registration.source_id) != "migration":
            continue
        if len(primary) != 1:
            code = "SOURCE_RELATION_AMBIGUOUS" if primary else "SOURCE_RELATION_REQUIRED"
            diagnostics.append((code, registration.source_id))
            continue
        kind = (
            SourceRelationKind.LOCALIZED_MEMBER_OF
            if registration.kind is SourceKind.LOCALIZED_STRINGS
            else SourceRelationKind.TRANSLATION_FOR
        )
        relations.append(
            SourceRelation(
                stable_relation_id(kind, registration.source_id, primary[0]),
                kind,
                registration.source_id,
                primary[0],
            )
        )
    for registration in registrations:
        if (
            registration.bilingual_capability is BilingualCapability.REQUIRES_RELATION
            and not any(item.from_source_id == registration.source_id for item in relations)
            and not any(
                code == "SOURCE_RELATION_REQUIRED" and source == registration.source_id for code, source in diagnostics
            )
        ):
            diagnostics.append(("SOURCE_RELATION_REQUIRED", registration.source_id))
    return SourceRegistrySnapshot(tuple(registrations), tuple(relations), tuple(diagnostics))


def legacy_source_role(value: SourceRegistration | Mapping[str, Any]) -> str | None:
    """Return a legacy workflow role without reintroducing it into schema v3.

    Canonical registrations preserve migration-only fields inside ``legacy``.
    Old descriptors remain readable through this facade until their project is
    migrated, so presentation callers never need to inspect a top-level role.
    """

    if isinstance(value, SourceRegistration):
        legacy = dict(value.legacy)
        role = legacy.get("role")
    else:
        nested = value.get("legacy")
        if isinstance(nested, Mapping):
            role = nested.get("role")
        elif "source_id" not in value or "bilingual_capability" not in value:
            role = value.get("role")
        else:
            role = None
    normalized = "" if role is None else str(role).strip().lower()
    return normalized or None


def _source_shape(format_id: FormatId) -> tuple[SourceKind, BilingualCapability]:
    if format_id is FormatId.PLUGIN_SSE:
        return SourceKind.PLUGIN, BilingualCapability.NONE
    if format_id in {FormatId.STRINGS, FormatId.DLSTRINGS, FormatId.ILSTRINGS}:
        return SourceKind.LOCALIZED_STRINGS, BilingualCapability.REQUIRES_RELATION
    if format_id in {FormatId.XML_EET, FormatId.XML_XT, FormatId.JSON_PARATRANZ, FormatId.JSON_TRANSBRIDGE}:
        return SourceKind.BILINGUAL, BilingualCapability.SELF_CONTAINED
    return SourceKind.TRANSLATION, BilingualCapability.REQUIRES_RELATION


def _legacy_format_id(value: Mapping[str, Any], location: str) -> FormatId:
    raw = value.get("format_id")
    if raw:
        return FormatId(str(raw))
    kind = str(value.get("type") or "").lower()
    suffix = os.path.splitext(location)[1].lower()
    if kind in {"esp", "esm", "esl", "plugin"} or suffix in {".esp", ".esm", ".esl"}:
        return FormatId.PLUGIN_SSE
    if suffix in {".strings", ".dlstrings", ".ilstrings"}:
        return FormatId(f"strings{suffix}")
    if suffix == ".xml":
        return FormatId.XML_EET
    if suffix == ".json":
        return FormatId.JSON_TRANSBRIDGE
    raise ValueError("legacy Project source format cannot be inferred")
