# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Explicit, non-overwriting import of reviewed FOMOD entries."""

from collections import defaultdict
import json
from pathlib import Path

from transbridge.application.fomod.review import ReviewReport
from transbridge.application.io import EntryKey
from transbridge.config.text_encoding import TextEncodingDefaults
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.translation_memory.library import DictionaryLibrary
from transbridge.translation_memory.library_matching import locate_entry
from transbridge.translation_memory.library_tm_adapter import normalize_library_locale


def save_personal(report: ReviewReport, base_dir, defaults, target_locale: str) -> str:
    if report.status != "published" or not report.inputs or report.inputs[3] != target_locale:
        raise ValueError("请从已发布的同语言成果中选择译文")
    language = (defaults or TextEncodingDefaults()).load().source_language
    library = DictionaryLibrary(
        base_dir,
        game="skyrimse",
        source_locale=normalize_library_locale(language),
        target_locale=normalize_library_locale(target_locale),
    )
    groups = defaultdict(list)
    skipped = 0
    for row in report.rows:
        if row.kind != "plugin" or not row.reusable:
            continue
        mod = Path(row.path).stem
        key = EntryKey.deserialize(row.key.removeprefix("plugin:"))
        entry = TranslationEntry(
            key.local_key,
            key.local_key,
            row.original,
            row.translation,
            row.stage,
            row.context,
            form_id_with_plugin=row.native_form,
            entry_key=key,
        )
        if locate_entry(entry, mod).locator != json.loads(row.identity)[1]:
            skipped += 1
            continue
        groups[mod].append(entry)
    inserted = protected = 0
    for mod, entries in groups.items():
        stats = library.save_personal_import(entries, mod, overwrite=False)
        inserted += stats.inserted
        protected += stats.protected + stats.unchanged
    return f"个人词典已新增 {inserted} 条，保留已有 {protected} 条，跳过定位不一致 {skipped} 条。"
