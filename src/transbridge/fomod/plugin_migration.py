# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""FOMOD historical plugin text is display text, not a bilingual collection."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import replace
import json
from pathlib import Path
import struct

from transbridge.application.fomod.review import ReviewRow, ReviewSession
from transbridge.config.text_encoding import TEXT_LANGUAGES
from transbridge.parser.plugin_parser import PluginParser
from transbridge.translation_memory.library_matching import locate_entry
from transbridge.translation_memory.library_tm_adapter import normalize_library_locale

from .plugin_pairing import PluginPair


def choose_pairs(pairs, old_root: Path | None, review: ReviewSession):
    chosen = set()
    for pair in pairs:
        if pair.alternatives:
            row = review.resolve(
                ReviewRow(
                    "pair:" + pair.relative_path,
                    "pair",
                    pair.relative_path,
                    pair.relative_path,
                    source="conflict",
                    candidates=pair.alternatives,
                    reason=pair.reason,
                )
            )
            review.add(row)
            if row.source == "manual":
                if not old_root or row.translation not in pair.alternatives or row.translation in chosen:
                    raise ValueError(f"请检查 {pair.relative_path} 的旧插件配对，一个旧插件只能使用一次")
                chosen.add(row.translation)
                pair = replace(pair, old=old_root / row.translation)
            elif row.needs_review:
                continue
        elif pair.reason:
            review.notices.append(f"{pair.relative_path}  {pair.reason}")
        yield pair


def _index(path, encodings, target, review):
    grouped = defaultdict(list)
    if path is None:
        return grouped
    options = encodings.read_options()
    if target:
        language = next(
            (name for name, _ in TEXT_LANGUAGES if normalize_library_locale(name) == normalize_library_locale(target)),
            encodings.target_language,
        )
        options.update(input_encoding=encodings.output_encoding, source_language=language)
        if any(
            (path.parent / "Strings" / f"{path.stem}_{language}.{suffix}").is_file()
            for suffix in ("strings", "dlstrings", "ilstrings")
        ):
            options["language"] = language
    try:
        entries = PluginParser().parse_plugin(path, **options, raise_on_error=True)
    except (OSError, ValueError, RuntimeError, struct.error) as exc:
        review.notices.append(f"已跳过无法读取的旧插件 {path.name}（{type(exc).__name__}）")
        return grouped
    for entry in entries:
        grouped[entry.key].append(entry)
    return grouped


def _unique(entries, current, new: Path, previous: Path | None):
    if len(entries) != 1:
        return None
    other = entries[0]
    # Include the resolved master, field and index. Local keys alone can collide after master edits.
    old = locate_entry(other, new.stem)
    if previous and previous.name.casefold() != new.name.casefold() and old.owner == previous.name.casefold():
        # A confirmed rename can only remap the plugin's own records, never a master.
        if current.owner != new.name.casefold():
            return None
        form = old.native_form_id.partition("|")[0]
        old = locate_entry(replace(other, form_id_with_plugin=f"{form}|{new.name}"), new.stem)
    if old.locator != current.locator:
        return None
    return other.original


def plugin_rows(pair: PluginPair, source, entries, planned, review: ReviewSession, target_locale: str):
    previous = _index(pair.old, source.encodings, target_locale, review)
    baseline = _index(pair.old_original, source.encodings, None, review)
    counts = Counter(entry.key for entry in entries)
    conflicts = {c.entry_key: c for c in planned.conflicts}
    selected = {c.entry_key: c for c in planned.selected}
    rows = {}
    active = set(planned.unresolved) | selected.keys() | conflicts.keys()
    for entry in entries:
        key = entry.identity
        if key not in active:
            continue
        locator = locate_entry(entry, pair.new.stem)
        row = ReviewRow(
            "plugin:" + key.serialize(),
            "plugin",
            pair.relative_path,
            entry.original,
            context=entry.context or "",
            reference=entry.key,
            native_form=locator.native_form_id,
            identity=json.dumps((entry.key, locator.locator, key.original), ensure_ascii=False),
        )
        old = _unique(previous[entry.key], locator, pair.new, pair.old)
        before = _unique(baseline[entry.key], locator, pair.new, pair.old_original)
        tm = selected.get(key)
        ambiguous = counts[entry.key] > 1 or len(previous[entry.key]) > 1 or len(baseline[entry.key]) > 1
        if ambiguous and previous[entry.key]:
            row = replace(
                row,
                source="conflict",
                reason="同一定位有多条译文，需核对原文",
                candidates=tuple(dict.fromkeys(e.original for e in previous[entry.key])),
            )
        elif before and before != entry.original:
            row = replace(
                row,
                source="changed",
                translation=tm.translation if tm else "",
                candidates=(old,) if old and old != before else (),
                reason="与旧版原文不同",
                previous_original=before,
            )
        elif before and old and old != before:
            row = replace(row, source="old", translation=old, reason="旧原文与新版一致")
        elif key in conflicts:
            row = replace(
                row,
                source="conflict",
                reason=conflicts[key].reason,
                candidates=tuple(c.translation for c in conflicts[key].alternatives),
            )
        elif tm:
            row = replace(
                row,
                source="dictionary",
                translation=tm.translation,
                reason=", ".join(item.source for item in tm.source_chain),
                stage=tm.resulting_stage,
            )
        elif old and old != entry.original:
            row = replace(row, source="inferred", reason="没有对应旧原文，请核对旧译", candidates=(old,))
        rows[key] = review.resolve(row)
    return rows
