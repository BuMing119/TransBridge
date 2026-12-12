# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read migration proposals without consulting the target collection."""

from __future__ import annotations

import json

from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.converter.dsd_metadata import dsd_native_fields
from transbridge.converter.translation_entry import TranslationEntry

from .contracts import FormatId, ParseRequest, SourceDescriptor
from .identity import EntryKey
from .migration_entry import ImportedEntry, MigrationImportError, check_import_cancelled, dsd_record_key
from .paratranz import ParatranzJsonAdapter
from .paratranz_mapping import PARATRANZ_SYSTEM


def parse_migration_json(
    content: bytes,
    format_id: FormatId,
    source: SourceDescriptor,
    context: RequestContext | None,
    *,
    cancellation: object | None = None,
) -> tuple[tuple[ImportedEntry, ...], int]:
    if format_id is FormatId.JSON_PARATRANZ:
        request_context = context or RequestContext("ui.migration-import")
        result = ParatranzJsonAdapter().parse(
            ParseRequest(source, request_context, format_hint=format_id, cancellation=cancellation)
        )
        if result.outcome is OperationOutcome.CANCELLED:
            raise MigrationImportError("IMPORT_CANCELLED", "已取消导入翻译文件。")
        if result.outcome is not OperationOutcome.COMPLETED:
            diagnostic = result.diagnostics[0] if result.diagnostics else None
            code = "MIGRATION_JSON_INVALID" if diagnostic is None else diagnostic.code
            message = "ParaTranz JSON 无法完整解析。" if diagnostic is None else diagnostic.message
            raise MigrationImportError(code, message)
        return tuple(
            ImportedEntry(
                item.entry_key,
                item.key,
                item.key,
                item.translation,
                item.stage,
                original=item.original,
                requires_original_match=True,
            )
            for item in result.entries
        ), 0

    try:
        payload = json.loads(content.decode("utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise MigrationImportError("MIGRATION_JSON_ENCODING_INVALID", "JSON 必须使用 UTF-8 编码。") from exc
    except json.JSONDecodeError as exc:
        raise MigrationImportError(
            "MIGRATION_JSON_INVALID",
            f"JSON 语法无效（第 {exc.lineno} 行，第 {exc.colno} 列）。",
        ) from exc

    records = payload.get("entries") if isinstance(payload, dict) else payload
    if not isinstance(records, list):
        raise MigrationImportError("MIGRATION_JSON_ROOT_INVALID", "JSON 根节点必须是条目数组或 entries 数组。")

    if format_id is FormatId.JSON_DSD:
        from transbridge.converter.dsd_entries import parse_dsd_entries

        if any(not isinstance(record, dict) for record in records):
            raise MigrationImportError("MIGRATION_JSON_RECORD_INVALID", "DSD 记录必须是对象。")
        try:
            parsed = parse_dsd_entries(records)
        except (KeyError, TypeError, ValueError) as exc:
            raise MigrationImportError("MIGRATION_JSON_RECORD_INVALID", "记录不符合 DSD 格式。") from exc
        if any(dsd_record_key(entry) is None for entry in parsed):
            raise MigrationImportError("MIGRATION_DSD_LOCATOR_INVALID", "DSD 记录缺少插件归属或字段，无法安全匹配。")
        return tuple(
            ImportedEntry(
                entry.identity,
                entry.id,
                entry.key,
                entry.translation,
                entry.stage,
                original=entry.original if "original" in (dsd_native_fields(entry) or ()) else None,
                requires_original_match=entry.requires_original_match or entry.dsd_type == "QUST CNAM",
                dsd_key=dsd_record_key(entry),
            )
            for entry in parsed
        ), len(records) - len(parsed)

    entries: list[ImportedEntry] = []
    seen: set[tuple[EntryKey | None, str, str]] = set()
    for index, record in enumerate(records):
        check_import_cancelled(cancellation)
        if not isinstance(record, dict):
            raise MigrationImportError("MIGRATION_JSON_RECORD_INVALID", f"第 {index + 1} 条记录不是对象。")
        try:
            entry = TranslationEntry.from_dict(record)
        except (KeyError, TypeError, ValueError) as exc:
            raise MigrationImportError(
                "MIGRATION_JSON_RECORD_INVALID",
                f"第 {index + 1} 条记录不符合 {format_id.value} 格式。",
            ) from exc
        imported = ImportedEntry(
            entry.identity,
            entry.id,
            entry.key,
            entry.translation,
            entry.stage,
            # A saved ParaTranz ID is still remote metadata in a TransBridge file.
            external_refs=tuple(ref for ref in entry.external_refs if ref.system != PARATRANZ_SYSTEM),
            original=entry.original,
            requires_original_match=entry.requires_original_match,
        )
        identity = (imported.identity, imported.legacy_id, imported.legacy_key)
        if identity in seen:
            raise MigrationImportError("MIGRATION_SOURCE_KEY_DUPLICATE", f"第 {index + 1} 条记录重复声明同一词条。")
        seen.add(identity)
        entries.append(imported)
    return tuple(entries), 0
