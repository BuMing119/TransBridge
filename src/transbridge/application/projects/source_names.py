# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Resolve the filenames reserved by a project's primary sources."""

from collections.abc import Iterable
from pathlib import PureWindowsPath

from transbridge.application.contracts import DomainError, ErrorCategory
from transbridge.persistence.v2.variant import VariantSnapshot

from .entry_source_text import registered_source_namespace
from .source_content import source_content_identity
from .source_registry import SourceRegistrySnapshot, legacy_source_role
from .storage_contracts import SourceInfo


def primary_source_file_names(
    registry: SourceRegistrySnapshot,
    variant: VariantSnapshot,
    source_infos: Iterable[SourceInfo],
) -> dict[str, str]:
    stored_names = {item.namespace.value: item.name for item in source_infos}
    names = {}
    for source in registry.sources:
        if legacy_source_role(source) == "migration":
            continue
        raw_source = source.to_dict()
        identity = source_content_identity(raw_source)
        if identity is None and (namespace := registered_source_namespace(source, raw_source, variant)) is not None:
            identity = namespace.value
        name = stored_names.get(identity) or source.location or source.display_name
        if name and (basename := PureWindowsPath(name).name):
            names[source.source_id] = basename
    return names


def validate_primary_source_basename(name: str, existing_names: Iterable[str]) -> None:
    key = name.casefold()
    if any(item.casefold() == key for item in existing_names):
        raise DomainError(
            ErrorCategory.CONFLICT,
            "PROJECT_SOURCE_NAME_DUPLICATE",
            f"当前工程已有名为“{name}”的主来源文件。若要替换已有来源，请使用「工程 → 更新源文件…」。",
        )
