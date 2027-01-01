# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prepare one editable source and its optional translations without publishing it."""

from dataclasses import dataclass, replace
import hashlib
import logging
from pathlib import Path

from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.application.projects.prepared_source_results import prepare_parsed_source
from transbridge.application.projects.provisioning_models import PreparedProjectSource
from transbridge.config.text_encoding import DEFAULT_READ_POLICY, DEFAULT_SOURCE_LANGUAGE, DEFAULT_TEXT_ENCODING
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.persistence.v2.ids import ProjectId, VariantId, VariantRef

from .catalog import default_format_catalog
from .contracts import FormatId, ParseRequest, ProbeRequest, ProbeStatus, SourceDescriptor
from .open_file_options import OpenFileOptions
from .translation_import import prepare_translation_import
from .use_case import TranslationIoUseCase

OPEN_FILE_FORMATS = frozenset({
    FormatId.PLUGIN_SSE,
    FormatId.STRINGS,
    FormatId.DLSTRINGS,
    FormatId.ILSTRINGS,
    FormatId.BINARY_EET,
    FormatId.XML_EET,
    FormatId.XML_XT,
    FormatId.SST_SSU8,
    FormatId.SST_SSU9,
    FormatId.JSON_DSD,
    FormatId.JSON_PARATRANZ,
})


class OpenFileError(ValueError):
    """Keep the useful recovery instruction separate from parser diagnostics."""

    def __init__(self, reason: str, diagnostics=()) -> None:
        self.reason = reason
        self.diagnostics = tuple(diagnostics)
        super().__init__("\n".join(f"{d.code}: {d.message}" for d in self.diagnostics) or reason)


@dataclass(frozen=True, slots=True)
class OpenedTranslationFile:
    source: PreparedProjectSource
    strings_lookup: object = None
    note: str = ""


def apply_open_file_dictionary(collection, library, mod_file_id, *, plugin_scope=None):
    """Opening a plugin uses the same library and stage policy as explicit application."""
    from transbridge.application.projects.dictionary_apply import prepare_library_application

    if library is None:
        return collection, 0
    logger = logging.getLogger(__name__)
    try:
        plan = prepare_library_application(collection, library, mod_file_id=mod_file_id, plugin_scope=plugin_scope)
        stats = plan.result
        logger.info(
            "打开插件自动套用词典：%s（填入 %d 条，精确 %d 条，文本 %d 条，未命中 %d 条）",
            mod_file_id,
            stats.applied,
            stats.key_hits,
            stats.text_hits,
            stats.misses,
        )
        if not plan.states:
            return collection, 0
        translated = TranslationEntryCollection(
            replace(entry, translation=state[0], stage=state[1])
            if (state := plan.states.get(entry.identity))
            else entry
            for entry in collection
        )
        return translated, stats.applied
    except Exception:
        logger.warning("Could not apply optional dictionary while opening plugin", exc_info=True)
        return collection, 0


def prepare_open_file(
    path: str,
    options: OpenFileOptions,
    context: RequestContext,
    *,
    apply_dictionary=None,
    for_main_library: bool = False,
    allowed_formats: frozenset[FormatId] = OPEN_FILE_FORMATS,
    cancellation=None,
    input_encoding: str = DEFAULT_TEXT_ENCODING,
    source_language: str = DEFAULT_SOURCE_LANGUAGE,
    text_read_policy: str = DEFAULT_READ_POLICY,
):
    """Capture native content once for publication; never reparse it during commit."""
    source_path = Path(path).resolve(strict=True)
    content = source_path.read_bytes()
    descriptor = SourceDescriptor(str(source_path), source_path.name, len(content))
    hint = FormatId(options.format_hint) if options.format_hint else None
    catalog = default_format_catalog()
    probe = catalog.resolve(ProbeRequest(descriptor, content, hint))
    if probe.status is ProbeStatus.AMBIGUOUS:
        raise OpenFileError("文件格式不明确，请选择具体格式（例如 DSD JSON 或 ParaTranz JSON）。")
    if probe.status is not ProbeStatus.EXACT:
        raise OpenFileError("文件内容与所选格式不符或无法识别，请检查文件并选择正确格式。")
    format_id = probe.candidates[0]
    if format_id not in OPEN_FILE_FORMATS or format_id not in allowed_formats:
        raise OpenFileError("此入口不支持该来源格式。")
    read_options = {
        "input_encoding": input_encoding,
        "source_language": source_language,
        "text_read_policy": text_read_policy,
    }
    parse_options = (
        (("discover_sibling_strings", True), *read_options.items())
        if format_id is FormatId.PLUGIN_SSE
        else tuple(read_options.items())
        if format_id in {FormatId.STRINGS, FormatId.DLSTRINGS, FormatId.ILSTRINGS}
        else ()
    )
    request_options = (
        (*parse_options, ("capture_sst_export_facts", True)) if format_id is FormatId.PLUGIN_SSE else parse_options
    )
    parsed = TranslationIoUseCase(catalog).parse(
        ParseRequest(descriptor, context, format_id, options=request_options, cancellation=cancellation)
    )
    if parsed.outcome is OperationOutcome.CANCELLED:
        raise OpenFileError("已取消打开翻译文件。")
    if parsed.outcome is not OperationOutcome.COMPLETED or parsed.source_snapshot is None:
        raise OpenFileError("文件未完整解析，未添加到工程。", parsed.diagnostics)
    if parsed.source_snapshot.sha256 != hashlib.sha256(content).hexdigest():
        raise OpenFileError("读取期间来源文件已变化，请重新打开。")
    entries = parsed.entries
    if format_id is FormatId.JSON_PARATRANZ:
        entries = tuple(entry.to_translation_entry() for entry in entries)
    collection = TranslationEntryCollection(entries)
    strings_lookup, note = None, ""
    if options.translation_path:
        if options.translation_format_hint == "strings-directory" and format_id is not FormatId.PLUGIN_SSE:
            raise OpenFileError("Strings 目录只能应用到插件来源，请选择插件或使用其他译文文件。")
        imported = prepare_translation_import(
            options.translation_path,
            collection,
            format_hint=options.translation_format_hint,
            replace_existing=options.replace_existing,
            plugin_stem=source_path.stem if format_id is FormatId.PLUGIN_SSE else "",
            strings_lang=options.strings_lang,
            context=context,
            target_snapshot=parsed.source_snapshot,
            for_main_library=for_main_library,
            cancellation=cancellation,
            **read_options,
        )
        collection, strings_lookup = imported.collection, imported.strings_lookup
        if not imported.applied_count:
            note = "文件已打开；所选译文未产生更新，请检查匹配内容和保留/替换策略。"
    if format_id is FormatId.PLUGIN_SSE and apply_dictionary is not None:
        collection, _ = apply_dictionary(collection)
    prepared = prepare_parsed_source(
        str(source_path),
        tuple(collection),
        parsed.source_snapshot,
        format_id,
        parse_options,
        diagnostics=parsed.diagnostics,
    )
    return OpenedTranslationFile(prepared, strings_lookup, note)


def register_opened_source(commands, opened, context, authority):
    """Register the prepared bytes at the captured workbench revision."""
    (project_id, variant_id), project_revision, variant_revision = authority
    added = commands.add_prepared_source(
        opened.source,
        context,
        expected_variant_ref=VariantRef(VariantId(variant_id), ProjectId(project_id)),
        expected_project_revision=project_revision,
        expected_variant_revision=variant_revision,
    )
    if not added.is_success or added.value is None:
        raise OpenFileError("无法将这个文件添加到当前翻译版本。", added.diagnostics)
    value = added.value
    hydration = replace(
        value.hydration,
        source_id=value.source_id,
        reference_location=value.location or value.hydration.reference_location,
    )
    return hydration, ((project_id, variant_id), value.project_revision, value.variant_revision)
