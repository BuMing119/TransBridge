# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Pure legacy import matching; publication belongs to the collection."""

from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import replace
import logging

from transbridge.application.dialogue.record_fields import record_field_id
from transbridge.converter.dsd_metadata import DSD_LOCATOR_METADATA
from transbridge.converter.plugin_entry_metadata import PLUGIN_STRING_TABLE
from transbridge.converter.translation_entry import STAGE_TRANSLATED, TranslationEntry, _normalize_text
from transbridge.parser.eet_parser import EET_Entry, eet_entry_local_key
from transbridge.parser.strings_file import PluginStringsLookup
from transbridge.parser.xt import XT_Entry


def _type_field_base(context: str) -> str:
    return context.split("|")[0] if context else ""


def match_eet_updates(entries: Iterable[TranslationEntry], source: Iterable[EET_Entry]) -> Iterator[TranslationEntry]:
    """Exact id/original first, then original/type; first nonempty source wins."""
    all_eet = list(source)
    eet_by_id: dict[str, list[EET_Entry]] = defaultdict(list)
    for item in all_eet:
        eet_by_id[eet_entry_local_key(item)].append(item)
    unmatched = []
    for entry in entries:
        if entry.requires_original_match:
            candidates = [item for item in eet_by_id.get(entry.id, ()) if item.original == entry.original]
            if len(candidates) == 1:
                if candidates[0].traduit:
                    yield replace(entry, translation=candidates[0].traduit, stage=STAGE_TRANSLATED)
            else:
                logging.getLogger(__name__).warning(
                    "SOURCE_ORIGINAL_MATCH_REQUIRED: EET 词条 %s 无法由原文唯一定位，已跳过。", entry.key
                )
            continue
        for item in eet_by_id.get(entry.id, ()):
            if item.original == entry.original and item.traduit:
                yield replace(entry, translation=item.traduit, stage=STAGE_TRANSLATED)
                break
        else:
            unmatched.append(entry)
    if unmatched:
        fallback: dict[tuple[str, str], EET_Entry] = {}
        for item in all_eet:
            if item.traduit:
                fallback.setdefault((item.original, f"{item.grup}:{item.champ}"), item)
        for entry in unmatched:
            item = fallback.get((entry.original, _type_field_base(entry.context)))
            if item is not None:
                yield replace(entry, translation=item.traduit, stage=STAGE_TRANSLATED)


def match_xt_updates(entries: Iterable[TranslationEntry], source: Iterable[XT_Entry]) -> Iterator[TranslationEntry]:
    """Preserve exact-match no-op suppression and the legacy text fallback."""
    all_xt = list(source)
    xt_by_edid: dict[str, list[XT_Entry]] = defaultdict(list)
    for item in all_xt:
        xt_by_edid[item.edid].append(item)
    unmatched = []
    for entry in entries:
        left, _, right_with_other = entry.id.partition(":")
        right = right_with_other.split("|")[0]
        if entry.requires_original_match:
            candidates = [
                updated
                for edid in {left, right, f"[{right}]"}
                for item in xt_by_edid.get(edid, ())
                if item.source == entry.original
                and (updated := TranslationEntry.try_update_from_xt(entry, item)) is not None
            ]
            if len(candidates) == 1:
                if candidates[0] is not entry:
                    yield candidates[0]
            else:
                logging.getLogger(__name__).warning(
                    "SOURCE_ORIGINAL_MATCH_REQUIRED: XT 词条 %s 无法由原文唯一定位，已跳过。", entry.key
                )
            continue
        matched = False
        for edid in (left, right, f"[{right}]"):
            for item in xt_by_edid.get(edid, ()):
                updated = TranslationEntry.try_update_from_xt(entry, item)
                if updated is None:
                    continue
                if updated is not entry:
                    yield updated
                matched = True
                break
            if matched:
                break
        if not matched:
            unmatched.append(entry)
    if unmatched:
        fallback: dict[tuple[str, str], XT_Entry] = {}
        for item in all_xt:
            if item.dest:
                fallback.setdefault((_normalize_text(item.source), item.rec), item)
        for entry in unmatched:
            item = fallback.get((_normalize_text(entry.original), _type_field_base(entry.context)))
            if item is not None:
                yield replace(entry, translation=item.dest, stage=STAGE_TRANSLATED)


def _source_table(entry: TranslationEntry) -> tuple[str | None, bool]:
    """Prefer the captured table, then native or persisted field data from older projects."""
    metadata = dict(entry.metadata)
    hint = metadata.get(PLUGIN_STRING_TABLE)
    if isinstance(hint, (tuple, list)) and len(hint) == 2 and isinstance(hint[0], str) and type(hint[1]) is bool:
        return hint[0], hint[1]
    descriptor = entry.dsd_type
    locator = metadata.get(DSD_LOCATOR_METADATA)
    if not descriptor and isinstance(locator, (tuple, list)) and len(locator) == 4:
        descriptor = locator[1]
    if isinstance(descriptor, str) and descriptor:
        field = descriptor.replace(":", " ").rsplit(" ", 1)[-1]
    else:
        field = record_field_id(entry)
    if len(field) != 4:
        return None, False
    return PluginStringsLookup.table_for_type(field), False


def match_strings_updates(
    entries: Iterable[TranslationEntry], lookup: PluginStringsLookup, *, overwrite: bool
) -> Iterator[TranslationEntry]:
    """Scope shared IDs even when the translation directory contains only one of their tables."""
    first_table = {}
    shared_ids = set()
    candidates = []
    for entry in entries:
        if entry.string_id is None:
            continue
        # Older projects have no pinned table. Include protected rows when detecting collisions.
        table, shared = _source_table(entry)
        if shared or first_table.setdefault(entry.string_id, table) != table:
            shared_ids.add(entry.string_id)
        if overwrite or not entry.translation:
            candidates.append((entry, table))

    for entry, table in candidates:
        text = lookup.get_for_table(entry.string_id, table, source_shared=entry.string_id in shared_ids)
        if text is None or text == entry.original:
            continue
        yield replace(entry, translation=text, stage=STAGE_TRANSLATED)


def translated_plugin_texts(source: Iterable[TranslationEntry]) -> dict[str, str]:
    """Index usable translated plugin text before acquiring the target collection lock."""
    texts: dict[str, str] = {}
    for entry in source:
        if entry.requires_original_match:
            logging.getLogger(__name__).warning(
                "SOURCE_ORIGINAL_MATCH_REQUIRED: 已翻译插件词条 %s 无法证明原文，已跳过。", entry.key
            )
            continue
        if not entry.original.strip():
            continue
        previous = texts.setdefault(entry.id, entry.original)
        if previous != entry.original:
            raise ValueError(f"已翻译插件存在同一词条的冲突文本：{entry.id}")
    return texts


def match_plugin_updates(
    entries: Iterable[TranslationEntry], texts: dict[str, str], *, overwrite: bool
) -> Iterator[TranslationEntry]:
    """Match exact plugin ids; the caller commits only after exhausting the iterator."""
    matched_ids: set[str] = set()
    for entry in entries:
        text = texts.get(entry.id)
        if text is None:
            continue
        if entry.requires_original_match:
            logging.getLogger(__name__).warning(
                "SOURCE_ORIGINAL_MATCH_REQUIRED: 目标词条 %s 需要原文匹配，已跳过。", entry.key
            )
            continue
        if entry.id in matched_ids:
            raise ValueError(f"已翻译插件词条对应多个目标词条：{entry.id}")
        matched_ids.add(entry.id)
        if text in (entry.original, entry.translation) or (entry.translation and not overwrite):
            continue
        yield replace(entry, translation=text, stage=STAGE_TRANSLATED)
