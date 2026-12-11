# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""External bilingual file import into named main translation libraries."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from transbridge.application.contracts import RequestContext
from transbridge.application.io.catalog import default_format_catalog
from transbridge.application.io.contracts import FormatId, ProbeRequest, ProbeStatus, SourceDescriptor
from transbridge.application.io.open_file_options import OpenFileOptions
from transbridge.application.io.open_translation_file import OPEN_FILE_FORMATS, prepare_open_file
from transbridge.application.io.stage_policy import DEFAULT_STAGE_POLICY
from transbridge.application.tasks.controls import CancellationToken
from transbridge.config.text_encoding import DEFAULT_READ_POLICY, DEFAULT_SOURCE_LANGUAGE, DEFAULT_TEXT_ENCODING
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.translation_memory.library import DictionaryLibrary


@dataclass(frozen=True, slots=True)
class MainLibraryImportRequest:
    source_path: str
    main_name: str
    create_new: bool
    game: str = "skyrimse"
    source_locale: str = "en"
    target_locale: str = "zh"
    base_dir: Path | None = None
    format_hint: str | None = None
    translation_path: str | None = None
    translation_format_hint: str | None = None
    strings_lang: str = "chinese"
    input_encoding: str = DEFAULT_TEXT_ENCODING
    source_language: str = DEFAULT_SOURCE_LANGUAGE
    text_read_policy: str = DEFAULT_READ_POLICY
    activate: bool = False


@dataclass(frozen=True, slots=True)
class MainLibraryImportResult:
    main_name: str
    imported_count: int
    total_entries: int
    eligible_entries: int
    activated: bool
    note: str = ""


def _check_cancelled(cancellation: object | None) -> None:
    if cancellation is None:
        return
    state = getattr(cancellation, "is_cancelled", None)
    cancelled = bool(state() if callable(state) else state) if state is not None else False
    if not cancelled:
        is_set = getattr(cancellation, "is_set", None)
        cancelled = bool(is_set()) if callable(is_set) else False
    if cancelled:
        raise ValueError("已取消导入主库。")


def _probe_source_format(source_path: Path, format_hint: str | None) -> FormatId:
    content = source_path.read_bytes()
    descriptor = SourceDescriptor(str(source_path), source_path.name, len(content))
    hint = FormatId(format_hint) if format_hint else None
    probe = default_format_catalog().resolve(ProbeRequest(descriptor, content, hint))
    if probe.status is ProbeStatus.AMBIGUOUS:
        raise ValueError("文件格式不明确，请选择具体格式（例如 DSD JSON 或 ParaTranz JSON）。")
    if probe.status is not ProbeStatus.EXACT:
        raise ValueError("文件内容与所选格式不符或无法识别，请检查文件并选择正确格式。")
    format_id = probe.candidates[0]
    if format_id not in OPEN_FILE_FORMATS:
        raise ValueError("主库导入暂不支持该文件格式。")
    return format_id


def _entry_from_snapshot(item) -> TranslationEntry:
    return TranslationEntry(
        id=item.legacy_id,
        key=item.entry_key.local_key,
        original=item.original,
        translation=item.translation,
        stage=item.stage,
        context=item.context,
        entry_key=item.entry_key,
        external_refs=item.external_refs,
        revision=item.revision,
        provenance=item.provenance,
        metadata=item.metadata,
        string_id=item.string_id,
        requires_original_match=item.requires_original_match,
    )


def _normalize_cancellation(cancellation: object | None) -> object | None:
    if cancellation is None or hasattr(cancellation, "is_cancelled"):
        return cancellation
    if callable(getattr(cancellation, "is_set", None)):
        return CancellationToken(cancellation)
    return cancellation


def import_main_library_from_file(
    request: MainLibraryImportRequest,
    context: RequestContext,
    *,
    cancellation: object | None = None,
) -> MainLibraryImportResult:
    """Parse an external bilingual source (or paired plugin) and write it to a named main library."""
    cancellation = _normalize_cancellation(cancellation)
    _check_cancelled(cancellation)
    main_name = request.main_name.strip()
    if not main_name:
        raise ValueError("主库名称不能为空。")

    source_file = Path(request.source_path).resolve(strict=True)
    # Construct without projection_factory so an active project's terminology scheme cannot rewrite main libraries.
    library = DictionaryLibrary(
        request.base_dir,
        game=request.game,
        source_locale=request.source_locale,
        target_locale=request.target_locale,
    )
    existing_mains = library.list_mains()
    if request.create_new and main_name in existing_mains:
        raise ValueError(f"主库已存在：{main_name}")
    if not request.create_new and main_name not in existing_mains:
        raise ValueError(f"找不到主库：{main_name}")

    _check_cancelled(cancellation)
    format_id = _probe_source_format(source_file, request.format_hint)
    translation_path = (request.translation_path or "").strip()
    if format_id is FormatId.PLUGIN_SSE and not translation_path:
        raise ValueError(
            "单个插件文件仅包含原文，无法直接导入主库。请同时选择配对的译文来源"
            "（已汉化插件、Strings 目录、EET、xTranslator XML/SST、DSD JSON 或 ParaTranz JSON）。"
        )

    opened = prepare_open_file(
        str(source_file),
        OpenFileOptions(
            format_hint=request.format_hint,
            translation_path=translation_path or None,
            translation_format_hint=request.translation_format_hint,
            strings_lang=request.strings_lang,
            replace_existing=True,
        ),
        context,
        apply_dictionary=None,
        for_main_library=True,
        cancellation=cancellation,
        input_encoding=request.input_encoding,
        source_language=request.source_language,
        text_read_policy=request.text_read_policy,
    )
    _check_cancelled(cancellation)
    hydration = opened.source.hydration
    if hydration is None:
        raise ValueError("无法读取已解析词条，未导入主库。")

    entries = tuple(_entry_from_snapshot(item) for item in hydration.entries)
    eligible_entries = sum(
        1
        for entry in entries
        if entry.original.strip()
        and entry.translation.strip()
        and DEFAULT_STAGE_POLICY.allows_tm_write(entry.stage, entry.translation, original=entry.original)
    )
    if eligible_entries == 0:
        raise ValueError(
            "所选文件不包含可入库的双语译文词条（仅收录非空且状态为已翻译、已检查或已审校的词条），未创建或修改主库。"
        )

    def checkpoint() -> None:
        _check_cancelled(cancellation)

    imported_count = library.save(
        entries,
        source_file.stem,
        main=main_name,
        create_main=request.create_new,
        require_main=not request.create_new,
        activate_main=request.activate,
        checkpoint=checkpoint,
    )

    return MainLibraryImportResult(
        main_name=main_name,
        imported_count=imported_count,
        total_entries=len(entries),
        eligible_entries=eligible_entries,
        activated=bool(request.activate),
        note=opened.note,
    )


__all__ = [
    "MainLibraryImportRequest",
    "MainLibraryImportResult",
    "import_main_library_from_file",
]
