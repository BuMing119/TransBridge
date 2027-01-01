# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prepare translation migrations as exact EntryKey proposals without mutating their target."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import logging
from pathlib import Path

from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.config.text_encoding import DEFAULT_READ_POLICY, DEFAULT_SOURCE_LANGUAGE, DEFAULT_TEXT_ENCODING
from transbridge.converter.dsd_metadata import dsd_native_fields, dsd_quest_index
from transbridge.converter.eet_matching import known_editor_id
from transbridge.converter.sst_matching import target_locator
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.parser.xt.sst_parser import SST_Parser

from .catalog import FormatCatalog
from .contracts import FormatId, ParseRequest, ProbeRequest, ProbeStatus, SourceDescriptor
from .identity import EntryKey
from .migration_entry import DsdKey, ImportedEntry, MigrationImportError, check_import_cancelled, dsd_record_key
from .migration_json import parse_migration_json
from .stage_policy import DEFAULT_STAGE_POLICY

_JSON_FORMATS = frozenset({
    FormatId.JSON_PARATRANZ,
    FormatId.JSON_DSD,
    FormatId.JSON_TRANSBRIDGE,
})
_SST_FORMATS = frozenset({FormatId.SST_SSU8, FormatId.SST_SSU9})
_DSD_EXPLICIT_INDEX_FIELDS = frozenset({"QUST CNAM", "REGN RDMP"})
logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class MigrationImportDraft:
    source_path: str
    format_id: FormatId
    states: tuple[tuple[EntryKey, tuple[str, int]], ...]
    skipped_unmatched: int = 0
    skipped_conflicts: int = 0

    def state_mapping(self) -> dict[EntryKey, tuple[str, int]]:
        return dict(self.states)


def prepare_migration_import(
    source_path: str | Path,
    target: TranslationEntryCollection,
    *,
    format_hint: FormatId | str | None = None,
    context: RequestContext | None = None,
    require_original_match: bool = False,
    for_main_library: bool = False,
    for_personal_library: bool = False,
    input_encoding: str = DEFAULT_TEXT_ENCODING,
    source_language: str | None = None,
    text_read_policy: str = DEFAULT_READ_POLICY,
    cancellation: object | None = None,
) -> MigrationImportDraft:
    """Parse and map one source without changing ``target``.

    Every accepted proposal names an existing target ``EntryKey``. Offline
    ParaTranz JSON matches only by decoded local key and exact original.
    Plugin locator conflicts require exact original text; indistinguishable or
    unproved entries are skipped. Other ambiguous mappings or conflicting
    proposals still reject the whole draft.
    """

    check_import_cancelled(cancellation)
    path = Path(source_path)
    try:
        content = path.read_bytes()
    except OSError as exc:
        raise MigrationImportError(
            "MIGRATION_SOURCE_READ_FAILED",
            f"无法读取迁移源（{type(exc).__name__}）。",
        ) from exc

    hint = _coerce_format_hint(format_hint)
    source = SourceDescriptor(str(path), path.name, len(content))
    probe = FormatCatalog().resolve(ProbeRequest(source, content, hint))
    if probe.status is ProbeStatus.AMBIGUOUS:
        candidates = "、".join(item.value for item in probe.candidates)
        raise MigrationImportError(
            "MIGRATION_FORMAT_AMBIGUOUS",
            f"迁移源同时符合多个格式（{candidates}），请选择明确格式。",
        )
    if probe.status is ProbeStatus.UNSUPPORTED:
        raise MigrationImportError("MIGRATION_FORMAT_UNSUPPORTED", "无法识别迁移源格式或文件内容不完整。")

    format_id = probe.candidates[0]
    if format_id not in _JSON_FORMATS | _SST_FORMATS | {FormatId.PLUGIN_SSE, FormatId.BINARY_EET}:
        raise MigrationImportError("MIGRATION_FORMAT_UNSUPPORTED", f"当前迁移入口不支持 {format_id.value}。")

    skipped_conflicts = 0
    check_import_cancelled(cancellation)
    if format_id is FormatId.PLUGIN_SSE:
        read_options = (
            ("input_encoding", input_encoding),
            ("source_language", DEFAULT_SOURCE_LANGUAGE if source_language is None else source_language),
            ("text_read_policy", text_read_policy),
        )
        imported, skipped_conflicts = _parse_plugin(source, context, read_options, cancellation=cancellation)
    elif format_id in _JSON_FORMATS:
        imported, skipped_conflicts = parse_migration_json(
            content, format_id, source, context, cancellation=cancellation
        )
    elif format_id is FormatId.BINARY_EET:
        imported = _parse_binary_eet(content, allow_database=not for_personal_library, cancellation=cancellation)
    else:
        imported = _parse_sst(path, content, format_id, cancellation=cancellation)
    check_import_cancelled(cancellation)
    if not imported:
        if skipped_conflicts:
            return MigrationImportDraft(str(path), format_id, (), skipped_conflicts=skipped_conflicts)
        raise MigrationImportError("MIGRATION_SOURCE_EMPTY", "迁移源中没有可导入的条目。")

    # Migration can promote stage 0 to translated. Check the original status before mapping.
    for_dictionary = for_main_library or for_personal_library
    translated = tuple(
        item
        for item in imported
        if item.translation
        and (not for_dictionary or DEFAULT_STAGE_POLICY.allows_tm_write(item.stage, item.translation))
    )
    if not translated:
        if for_dictionary:
            return MigrationImportDraft(str(path), format_id, (), skipped_conflicts=skipped_conflicts)
        code = "MIGRATION_SST_NO_TRANSLATIONS" if format_id in _SST_FORMATS else "MIGRATION_SOURCE_NO_TRANSLATIONS"
        raise MigrationImportError(code, "迁移源中没有非空译文，未修改当前版本。")

    if format_id in {*_SST_FORMATS, FormatId.BINARY_EET}:
        occurrences = Counter((item.sst_key, item.original) for item in imported)
        unique = tuple(item for item in translated if occurrences[(item.sst_key, item.original)] == 1)
        skipped_conflicts += len(translated) - len(unique)
        translated = unique
    states, unmatched, unproved = _map_to_target(
        translated,
        target,
        format_id=format_id,
        require_original_match=require_original_match and format_id is not FormatId.PLUGIN_SSE,
        match_supplied_originals=for_dictionary and format_id is not FormatId.PLUGIN_SSE,
        cancellation=cancellation,
    )
    skipped_conflicts += unproved
    if not states and not skipped_conflicts:
        if translated and (dsd_key := translated[0].dsd_key) is not None:
            owner = dsd_key.form.partition("|")[2]
            raise MigrationImportError(
                "MIGRATION_NO_PROVABLE_MATCHES",
                f"DSD 中 {unmatched} 条译文均未匹配。请确认当前原文来源包含对应记录"
                f"（首条所属插件为 {owner}），并核对 FormID、字段和索引。",
            )
        raise MigrationImportError("MIGRATION_NO_PROVABLE_MATCHES", "没有译文能唯一映射到当前版本词条。")
    if format_id is FormatId.PLUGIN_SSE:
        originals = {entry.identity: entry.original for entry in target}
        states = {key: state for key, state in states.items() if state[0] != originals[key]}
    return MigrationImportDraft(str(path), format_id, tuple(states.items()), unmatched, skipped_conflicts)


def _parse_plugin(
    source: SourceDescriptor,
    context: RequestContext | None,
    read_options: tuple[tuple[str, str], ...],
    *,
    cancellation: object | None = None,
) -> tuple[tuple[ImportedEntry, ...], int]:
    from .sse_plugin_adapter import SsePluginAdapter

    check_import_cancelled(cancellation)
    try:
        result = SsePluginAdapter().parse(
            ParseRequest(
                source,
                context or RequestContext("ui.migration-import"),
                format_hint=FormatId.PLUGIN_SSE,
                options=read_options,
                cancellation=cancellation,
            )
        )
    except Exception as exc:
        raise MigrationImportError("MIGRATION_PLUGIN_INVALID", "已翻译插件无法完整解析。") from exc
    if result.outcome is OperationOutcome.CANCELLED:
        raise MigrationImportError("IMPORT_CANCELLED", "已取消导入翻译文件。")
    if result.outcome is not OperationOutcome.COMPLETED:
        diagnostic = result.diagnostics[0] if result.diagnostics else None
        raise MigrationImportError(
            "MIGRATION_PLUGIN_INVALID" if diagnostic is None else diagnostic.code,
            "已翻译插件无法完整解析。" if diagnostic is None else diagnostic.message,
        )
    # A translated plugin contains only its current text, in `original`.
    # Its source namespace may differ; match record IDs against the target.
    return (
        tuple(
            ImportedEntry(
                None,
                entry.id,
                entry.id,
                entry.original,
                1,
                original=entry.original,
                requires_original_match=entry.requires_original_match,
            )
            for entry in result.entries
        ),
        result.stats.skipped,
    )


def _coerce_format_hint(value: FormatId | str | None) -> FormatId | None:
    if value is None or value == "":
        return None
    try:
        return value if isinstance(value, FormatId) else FormatId(value)
    except ValueError as exc:
        raise MigrationImportError("MIGRATION_FORMAT_HINT_INVALID", f"未知的迁移格式：{value}") from exc


def _parse_sst(
    path: Path, content: bytes, format_id: FormatId, *, cancellation: object | None = None
) -> tuple[ImportedEntry, ...]:
    check_import_cancelled(cancellation)
    try:
        parsed = SST_Parser.from_bytes(content, source_name=str(path))
    except Exception as exc:  # noqa: BLE001 - normalize all legacy parser failures at this boundary
        raise MigrationImportError("MIGRATION_SST_INVALID", "SST 文件无法完整解析。") from exc
    actual = FormatId.SST_SSU8 if content.startswith(b"SSU8") else FormatId.SST_SSU9
    if actual is not format_id:
        raise MigrationImportError("MIGRATION_FORMAT_HINT_CONFLICT", "所选 SST 格式与文件签名不一致。")

    imported: list[ImportedEntry] = []
    for entry in parsed.entries:
        key = (entry.form_id, entry.rec)
        imported.append(
            ImportedEntry(
                None,
                "",
                "",
                entry.translated_text,
                1 if entry.translated_text else 0,
                sst_key=key,
                original=entry.text,
                requires_original_match=True,
            )
        )
    return tuple(imported)


def _parse_binary_eet(
    content: bytes, *, allow_database: bool, cancellation: object | None = None
) -> tuple[ImportedEntry, ...]:
    from transbridge.converter.eet_entries import document_entries
    from transbridge.parser.eet_binary_codec import EetDocument

    check_import_cancelled(cancellation)

    try:
        document = EetDocument.from_bytes(content)
        if not allow_database and document.type_dt == 2:
            raise MigrationImportError("MIGRATION_EET_DATABASE", "BDD 词典数据库不能作为单个插件的配对译文。")
        entries = document_entries(document, check_cancelled=lambda: check_import_cancelled(cancellation))
    except MigrationImportError:
        raise
    except (ValueError, TypeError) as exc:
        raise MigrationImportError("MIGRATION_EET_INVALID", f"EET 文件无法完整解析：{exc}") from exc
    return tuple(
        ImportedEntry(
            None,
            "",
            "",
            entry.translation,
            1 if entry.translation else 0,
            sst_key=target_locator(entry),
            original=entry.original,
            requires_original_match=True,
            editor_id=entry.editor_id,
        )
        for entry in entries
    )


def _map_to_target(
    imported: tuple[ImportedEntry, ...],
    target: TranslationEntryCollection,
    *,
    format_id: FormatId,
    require_original_match: bool = False,
    match_supplied_originals: bool = False,
    cancellation: object | None = None,
) -> tuple[dict[EntryKey, tuple[str, int]], int, int]:
    check_import_cancelled(cancellation)
    by_key = {entry.identity: entry for entry in target}
    by_local_key: dict[str, set[EntryKey]] = {}
    by_legacy: dict[str, set[EntryKey]] = {}
    by_external: dict[tuple[str, str, str, object], set[EntryKey]] = {}
    by_sst: dict[tuple[int, str], set[EntryKey]] = {}
    by_dsd: dict[DsdKey, set[EntryKey]] = {}
    for entry in by_key.values():
        if format_id is FormatId.JSON_PARATRANZ:
            by_local_key.setdefault(entry.key, set()).add(entry.identity)
            continue
        if format_id is FormatId.JSON_DSD:
            if (dsd_key := dsd_record_key(entry)) is not None:
                by_dsd.setdefault(dsd_key, set()).add(entry.identity)
                if dsd_key.field in _DSD_EXPLICIT_INDEX_FIELDS and dsd_key.index is not None:
                    by_dsd.setdefault(dsd_key._replace(index=None), set()).add(entry.identity)
            continue
        for legacy in {entry.id, entry.key, entry.identity.local_key}:
            by_legacy.setdefault(legacy, set()).add(entry.identity)
        for reference in entry.external_refs:
            by_external.setdefault(reference.index_key, set()).add(entry.identity)
        sst_key = target_locator(entry)
        if sst_key is not None:
            by_sst.setdefault(sst_key, set()).add(entry.identity)

    proposals: dict[EntryKey, tuple[str, int]] = {}
    unmatched = 0
    unproved = 0
    unproved_locator = 0
    for source in imported:
        check_import_cancelled(cancellation)
        proven_dsd_index = False
        if (dsd_key := source.dsd_key) is not None:
            candidates = set(by_dsd.get(dsd_key, ()))
            proven_dsd_index = dsd_key.field in _DSD_EXPLICIT_INDEX_FIELDS and dsd_key.index is not None
            if (proven_dsd_index or dsd_key.field == "REGN RDMP") and len(candidates) != 1:
                unproved_locator += 1
                continue
        elif format_id is FormatId.JSON_PARATRANZ:
            candidates = by_local_key.get(source.legacy_key, set())
            if not candidates:
                unmatched += 1
                continue
            # A bare key cannot select a source namespace. Within one source,
            # exact original text can distinguish siblings sharing that key.
            if len(candidates) > 1 and len({key.namespace for key in candidates}) > 1:
                raise MigrationImportError(
                    "MIGRATION_MAPPING_AMBIGUOUS",
                    f"词条 {source.legacy_key!r} 出现在多个目标来源中，请选择单个来源后导入。",
                )
        else:
            candidates = set()
            if source.identity is not None and source.identity in by_key:
                candidates.add(source.identity)
            for legacy in {source.legacy_id, source.legacy_key, source.identity.local_key if source.identity else ""}:
                if legacy:
                    candidates.update(by_legacy.get(legacy, ()))
            for reference in source.external_refs:
                candidates.update(by_external.get(reference.index_key, ()))
            if source.sst_key is not None:
                candidates.update(by_sst.get(source.sst_key, ()))

        if source.editor_id:
            candidates = {
                key
                for key in candidates
                if not known_editor_id(by_key[key]) or known_editor_id(by_key[key]) == source.editor_id.casefold()
            }

        original_required = require_original_match or (match_supplied_originals and source.original is not None)
        if not original_required:
            original_required = (
                source.original is not None
                if proven_dsd_index
                else source.requires_original_match or any(by_key[key].requires_original_match for key in candidates)
            )
        if original_required:
            candidates = {key for key in candidates if by_key[key].original == source.original}
            if len(candidates) > 1 and dsd_key is not None and dsd_key.field == "QUST CNAM" and dsd_key.index is None:
                # A native indexless row proves the same selector as the legacy source.
                native = {
                    key
                    for key in candidates
                    if "original" in (dsd_native_fields(by_key[key]) or ()) and dsd_quest_index(by_key[key]) is None
                }
                candidates = native or candidates
            if len(candidates) != 1:
                unproved += 1
                continue
        if len(candidates) > 1:
            raise MigrationImportError(
                "MIGRATION_MAPPING_AMBIGUOUS",
                f"来源词条 {source.legacy_key!r} 可映射到多个当前词条，未执行导入。",
            )
        if not candidates:
            unmatched += 1
            continue
        target_key = next(iter(candidates))
        state = (source.translation, source.stage if source.stage != 0 else 1)
        previous = proposals.get(target_key)
        if previous is not None and previous != state:
            raise MigrationImportError(
                "MIGRATION_ENTRY_KEY_CONFLICT",
                f"多个来源记录为同一 EntryKey 提供了不同译文：{target_key.local_key}",
            )
        proposals[target_key] = state
    if unproved and not match_supplied_originals:
        logger.warning("SOURCE_ORIGINAL_MATCH_REQUIRED: %d 条冲突词条无法通过 key 和原文唯一匹配，已跳过。", unproved)
    if unproved_locator:
        logger.warning("SOURCE_LOCATOR_CONFLICT: 跳过 %d 条无法唯一匹配定位和条件的 DSD 词条。", unproved_locator)
    return proposals, unmatched, unproved + unproved_locator


__all__ = ["MigrationImportDraft", "MigrationImportError", "prepare_migration_import"]
