# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prepare XML/Strings migration on a detached collection using legacy matching."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.config.text_encoding import DEFAULT_READ_POLICY, DEFAULT_TEXT_ENCODING, language_from_suffix
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.parser.strings_file import PluginStringsLookup
from transbridge.parser.xt import XT_XmlParser

from .catalog import FormatCatalog
from .contracts import FormatId, ParseRequest, ProbeRequest, ProbeStatus, SourceDescriptor, SourceSnapshot
from .migration_import import MigrationImportError
from .migration_snapshot import detached_entries
from .strings_adapter import LocalizedStringsAdapter
from .xml_adapters import EetXmlAdapter, XtXmlAdapter


@dataclass(frozen=True)
class LegacyMigrationDraft:
    collection: TranslationEntryCollection
    strings_lookup: PluginStringsLookup | None = None
    applied_count: int = 0


def _check_cancelled(cancellation: object | None) -> None:
    if cancellation is None:
        return
    state = getattr(cancellation, "is_cancelled", None)
    cancelled = bool(state() if callable(state) else state) if state is not None else False
    if not cancelled:
        is_set = getattr(cancellation, "is_set", None)
        cancelled = bool(is_set()) if callable(is_set) else False
    if cancelled:
        raise MigrationImportError("IMPORT_CANCELLED", "已取消导入翻译文件。")


def prepare_legacy_migration(
    target: TranslationEntryCollection,
    *,
    eet_path: str | None = None,
    xt_path: str | None = None,
    strings_dir: str | None = None,
    plugin_stem: str = "",
    target_snapshot: SourceSnapshot | None = None,
    strings_lang: str = "english",
    context: RequestContext | None = None,
    overwrite_strings: bool = False,
    input_encoding: str = DEFAULT_TEXT_ENCODING,
    source_language: str | None = None,
    text_read_policy: str = DEFAULT_READ_POLICY,
    cancellation: object | None = None,
) -> LegacyMigrationDraft:
    """Preserve EET → XT → Strings matching/overwrite order without publishing.

    Every selected source must parse successfully before this draft can be used.
    Missing per-plugin Strings files remain a no-op for apply-to-all migrations.
    """
    _check_cancelled(cancellation)
    candidate = TranslationEntryCollection(detached_entries(target))
    lookup = None
    applied_count = 0
    try:
        if eet_path:
            _check_cancelled(cancellation)
            _require_xml_format(Path(eet_path), FormatId.XML_EET)
            applied_count += candidate.update_from_eet_xml(Path(eet_path))
        if xt_path:
            _check_cancelled(cancellation)
            _require_xml_format(Path(xt_path), FormatId.XML_XT)
            applied_count += candidate.apply_xt_entries(XT_XmlParser.from_file(xt_path).entries)
        if strings_dir:
            _check_cancelled(cancellation)
            if not plugin_stem and target_snapshot is not None and target_snapshot.format_id is FormatId.PLUGIN_SSE:
                # Reopened projects retain the plugin name without depending on its original path.
                plugin_stem = Path(target_snapshot.source.display_name or "").stem
            if source_language is None:
                source_language = language_from_suffix(strings_lang)
            read_options = (
                ("input_encoding", input_encoding),
                ("source_language", source_language),
                ("text_read_policy", text_read_policy),
            )
            lookup = _read_strings(
                Path(strings_dir), plugin_stem, strings_lang, context, read_options, cancellation=cancellation
            )
            if lookup:
                _check_cancelled(cancellation)
                applied_count += candidate.update_from_strings_lookup(lookup, overwrite=overwrite_strings)
    except MigrationImportError:
        raise
    except Exception as exc:
        raise MigrationImportError("MIGRATION_LEGACY_SOURCE_INVALID", f"迁移源无法完整解析：{exc}") from exc
    return LegacyMigrationDraft(candidate, lookup, applied_count)


def _require_xml_format(path: Path, format_id: FormatId) -> None:
    content = path.read_bytes()
    # The XML adapters also recognize BOM/UTF-16 input. Do not supply a format
    # hint: an explicit hint may otherwise accept unknown content as that format.
    adapter = EetXmlAdapter() if format_id is FormatId.XML_EET else XtXmlAdapter()
    probe = FormatCatalog(adapters=(adapter,)).resolve(
        ProbeRequest(SourceDescriptor(str(path), path.name, len(content)), content)
    )
    if probe.status is not ProbeStatus.EXACT or probe.candidates != (format_id,):
        raise MigrationImportError(
            "MIGRATION_LEGACY_SOURCE_INVALID",
            f"{path.name} 的内容不符合所选格式 {format_id.value}，请选择对应格式的 XML 文件。",
        )


def _read_strings(
    directory: Path,
    stem: str,
    language: str,
    context: RequestContext | None,
    read_options: tuple[tuple[str, str], ...],
    *,
    cancellation: object | None = None,
) -> PluginStringsLookup | None:
    if not directory.is_dir():
        raise MigrationImportError("MIGRATION_STRINGS_DIRECTORY_INVALID", f"Strings 目录不可用：{directory}")
    tables = {}
    for suffix, format_id in (
        (".strings", FormatId.STRINGS),
        (".dlstrings", FormatId.DLSTRINGS),
        (".ilstrings", FormatId.ILSTRINGS),
    ):
        _check_cancelled(cancellation)
        path = directory / f"{stem}_{language.capitalize()}{suffix}"
        if not path.exists():
            continue
        result = LocalizedStringsAdapter(format_id).parse(
            ParseRequest(
                SourceDescriptor(str(path), path.name),
                context or RequestContext("ui.migration-import"),
                options=read_options,
                cancellation=cancellation,
            )
        )
        if result.outcome is OperationOutcome.CANCELLED:
            raise MigrationImportError("IMPORT_CANCELLED", "已取消导入翻译文件。")
        if result.outcome is not OperationOutcome.COMPLETED:
            diagnostic = result.diagnostics[0] if result.diagnostics else None
            detail = diagnostic.message if diagnostic is not None else "文件无法完整解析"
            raise MigrationImportError("MIGRATION_STRINGS_INVALID", f"{path.name}：{detail}")
        tables[suffix] = {entry.string_id: entry.original for entry in result.entries}
    return PluginStringsLookup.from_tables(tables)
