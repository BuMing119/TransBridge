# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read a personal dictionary pair without opening or mutating a project."""

from dataclasses import dataclass
from pathlib import Path

from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.application.io.contracts import FormatId, ParseRequest, SourceDescriptor
from transbridge.application.io.migration_import import MigrationImportError
from transbridge.application.io.translation_import import prepare_translation_import
from transbridge.application.io.use_case import TranslationIoUseCase
from transbridge.application.tasks.controls import CancellationToken
from transbridge.config.text_encoding import TEXT_LANGUAGES, TextEncodings
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection

from .formats import TRANSLATION_FORMATS


class PairInputError(ValueError):
    """A message written for the person choosing the two files."""


@dataclass(frozen=True, slots=True)
class ParsedPair:
    entries: tuple[TranslationEntry, ...]
    matched: int
    note: str = ""


def read_pair(
    plugin: Path,
    translation: Path,
    context: RequestContext,
    *,
    encodings: TextEncodings,
    cancellation: CancellationToken,
) -> ParsedPair:
    """Keep the original plugin's locators and apply only validated donor translations."""
    cancellation.raise_if_cancelled()
    if plugin.samefile(translation):
        raise PairInputError("原文插件与译文不能是同一个文件。")
    parsed = TranslationIoUseCase().parse(
        ParseRequest(
            SourceDescriptor(str(plugin), plugin.name),
            context,
            FormatId.PLUGIN_SSE,
            options=tuple(encodings.read_options().items()),
            cancellation=cancellation,
        )
    )
    cancellation.raise_if_cancelled()
    if parsed.outcome is not OperationOutcome.COMPLETED:
        detail = parsed.diagnostics[0].message if parsed.diagnostics else "Plugin read failed"
        raise PairInputError("无法读取原文插件，请检查插件和对应的 Strings 文件。") from ValueError(detail)

    # Freshly parsed entries retain the native locators needed for DSD. No
    # project hydration, automatic dictionary application or export is involved.
    target = TranslationEntryCollection(parsed.entries)
    directory = translation.is_dir()
    try:
        draft = prepare_translation_import(
            str(translation),
            target,
            format_hint="strings-directory" if directory else None,
            allowed_formats=TRANSLATION_FORMATS,
            plugin_stem=plugin.stem,
            strings_lang=encodings.target_language,
            context=context,
            for_personal_library=True,
            cancellation=cancellation,
            **encodings.read_options(),
        )
    except MigrationImportError as exc:
        if exc.code == "MIGRATION_NO_PROVABLE_MATCHES":
            return ParsedPair(tuple(target), 0, "没有匹配的译文，请检查原文插件与译文文件是否对应。")
        if exc.code == "MIGRATION_SOURCE_EMPTY":
            return ParsedPair(tuple(target), 0, "译文文件中没有词条。")
        raise
    cancellation.raise_if_cancelled()
    note = ""
    if not draft.applied_count:
        language = dict(TEXT_LANGUAGES)[encodings.target_language]
        note = (
            f"找不到 {plugin.stem} 的{language} Strings 文件，请检查文件夹和语言。"
            if directory
            else "没有匹配的译文，请检查原文插件与译文文件是否对应。"
        )
    return ParsedPair(tuple(draft.collection), draft.applied_count, note)
