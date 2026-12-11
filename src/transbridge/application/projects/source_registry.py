# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Public source registry and workbench selection operations."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from transbridge.application.io import FormatId

from .legacy_source_registry import legacy_source_role, migrate_legacy_source_registry
from .source_registrations import (
    BilingualCapability,
    SourceKind,
    SourceRegistration,
    SourceRegistrySnapshot,
    SourceRelation,
    SourceRelationKind,
    normalize_source_location,
    stable_relation_id,
    stable_source_id,
)


def is_plugin_source(value: SourceRegistration | Mapping[str, Any]) -> bool:
    """Plugin capability is independent of the optional reference path."""
    if isinstance(value, SourceRegistration):
        return value.enabled and value.format_id is FormatId.PLUGIN_SSE
    if value.get("enabled", True) is False:
        return False
    legacy = value.get("legacy")
    legacy_values = legacy if isinstance(legacy, Mapping) else {}
    format_id = str(value.get("format_id") or "").strip().lower()
    kind = str(value.get("kind") or "").strip().lower()
    legacy_type = str(value.get("type") or legacy_values.get("type") or "").strip().lower()
    return (
        format_id == FormatId.PLUGIN_SSE.value
        or kind == SourceKind.PLUGIN.value
        or legacy_type in {"esp", "esm", "esl", "plugin"}
    )


def plugin_source_location(value: SourceRegistration | Mapping[str, Any]) -> str | None:
    """Return an optional reference, never use it to determine plugin capability."""
    if not is_plugin_source(value):
        return None
    if isinstance(value, SourceRegistration):
        return value.location or None
    legacy = value.get("legacy")
    legacy_values = legacy if isinstance(legacy, Mapping) else {}
    location = value.get("location") or value.get("path") or legacy_values.get("path")
    normalized = "" if location is None else str(location).strip()
    return normalized or None


def select_workbench_source(
    values: Iterable[Mapping[str, Any]],
    *,
    active_source_id: str | None = None,
) -> Mapping[str, Any]:
    """Choose a source for the legacy single-content Workbench projection."""

    sources = tuple(values)
    if active_source_id:
        for source in sources:
            identities = (source.get("source_id"), source.get("namespace"), source.get("location"))
            if active_source_id in {str(item) for item in identities if item is not None}:
                return source
    return next(
        (source for source in sources if legacy_source_role(source) == "primary"), sources[0] if sources else {}
    )


__all__ = [
    "BilingualCapability",
    "SourceKind",
    "SourceRegistration",
    "SourceRelation",
    "SourceRelationKind",
    "SourceRegistrySnapshot",
    "plugin_source_location",
    "migrate_legacy_source_registry",
    "legacy_source_role",
    "normalize_source_location",
    "stable_relation_id",
    "stable_source_id",
    "select_workbench_source",
]
