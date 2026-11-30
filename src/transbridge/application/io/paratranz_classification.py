# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One source-scoped classification and filename policy for ParaTranz artifacts."""

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
import hashlib
from heapq import merge
import re

from transbridge.converter.context_categories import EXPORT_CATEGORIES
from transbridge.converter.plugin_entry_metadata import plugin_source_order
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.parser.plugin.dialogue_order_evidence import DialogueOrderEvidence

from .dialogue_order_projection import project_dialogue_order, restore_dialogue_source_order
from .paratranz_context_order import (
    PARATRANZ_CONTEXT_ORDER_METADATA,
    context_orders,
    format_ordered_context,
    parse_ordered_context,
)
from .plugin_dialogue_order import dialogue_order_from_snapshot

PLUGIN_CLASSIFICATION_ORDER = "plugin.classification_order"
_FORM_ID = re.compile(r"[0-9A-Fa-f]{8}\Z")
_KEY_FORM_ID = re.compile(r"[^:]*:([0-9A-Fa-f]{8})\|[0-9]+(?:~.*)?\Z")
_CATEGORY_BY_CONTEXT = {
    context: (filename.removesuffix(".json"), "任务/" + filename if filename == "任务日志.json" else filename)
    for filename, contexts in EXPORT_CATEGORIES.items()
    for context in contexts
}


@dataclass(frozen=True, slots=True)
class ClassifiedGroup:
    category_id: str
    path: str
    entries: tuple[TranslationEntry, ...]


def classify_entries(
    entries: tuple[TranslationEntry, ...], *, dialogue_order: DialogueOrderEvidence | None = None
) -> tuple[ClassifiedGroup, ...]:
    """Classify a complete source before selection; never mutate its identities."""
    captured = [dict(entry.metadata).get(PLUGIN_CLASSIFICATION_ORDER) for entry in entries]
    if (
        dialogue_order is not None
        and dialogue_order.complete
        and all(type(order) is int and order >= 0 for order in captured)
        and len(set(captured)) == len(entries)
    ):
        ranked = sorted(zip(captured, entries, strict=True), key=lambda pair: pair[0])
        ordered = tuple(entry for _, entry in ranked)
        orders = tuple(order for order, _ in ranked)
    else:
        ordered, projected = project_dialogue_order(restore_dialogue_source_order(entries), dialogue_order)
        orders = range(len(ordered)) if projected else context_orders(ordered)
    titles = _quest_titles(ordered)
    quests = {_quest(entry) for entry in ordered if _quest(entry) is not None}
    filenames = _dialogue_filenames(quests, titles)
    groups = defaultdict(list)
    for entry, order in zip(ordered, orders, strict=True):
        quest = _quest(entry)
        if quest is not None:
            category, path = f"dialogue:{quest or '未关联任务'}", filenames[quest]
        else:
            context, _ = parse_ordered_context(entry.context)
            base = (context or "").partition("|")[0]
            category, path = _CATEGORY_BY_CONTEXT.get(base, ("其他", "其他.json"))
        metadata = dict(entry.metadata)
        metadata[PARATRANZ_CONTEXT_ORDER_METADATA] = order
        groups[category, path].append(
            replace(entry, context=format_ordered_context(entry.context, order), metadata=tuple(metadata.items()))
        )
    result = tuple(ClassifiedGroup(category, path, tuple(items)) for (category, path), items in sorted(groups.items()))
    if len({group.path.casefold() for group in result}) != len(result):
        raise ValueError("分类文件路径冲突，未合并不同分类。")
    return result


def capture_plugin_classification_orders(entries, blank_slots, snapshot, *, cancellation=None):
    """Keep export numbers when a project discards the blank fields needed to lay out dialogue blocks."""
    if not entries or not blank_slots:
        return {}
    evidence = dialogue_order_from_snapshot(snapshot, cancellation=cancellation)
    if evidence is None or not evidence.complete or not evidence.records:
        return {}
    complete = tuple(merge(entries, blank_slots, key=plugin_source_order))
    cancelled = (lambda: cancellation.is_cancelled) if cancellation is not None else None
    ordered, projected = project_dialogue_order(complete, evidence, cancellation=cancelled)
    if not projected:
        return {}
    return {
        entry.identity: ((PLUGIN_CLASSIFICATION_ORDER, index),)
        for index, entry in enumerate(ordered)
        if entry.original.strip()
    }


def classify_selection(
    entries: tuple[TranslationEntry, ...],
    complete: tuple[TranslationEntry, ...],
    *,
    dialogue_order: DialogueOrderEvidence | None = None,
) -> tuple[ClassifiedGroup, ...]:
    """Number and classify the complete source before projecting the selected rows."""
    selected = {entry.identity: entry for entry in entries}
    if len(selected) != len(entries):
        raise ValueError("分类包含重复词条身份。")
    complete_keys = {entry.identity for entry in complete}
    if len(complete_keys) != len(complete):
        raise ValueError("分类的完整来源包含重复词条身份。")
    if not selected.keys() <= complete_keys:
        raise ValueError("分类的完整来源未覆盖所选词条。")
    groups = []
    for group in classify_entries(complete, dialogue_order=dialogue_order):
        items = tuple(
            _selected_entry(selected[entry.identity], entry) for entry in group.entries if entry.identity in selected
        )
        if items:
            groups.append(replace(group, entries=items))
    return tuple(groups)


def _selected_entry(actual, projected):
    """Keep current translations/states while borrowing only the export display projection."""
    metadata = dict(actual.metadata)
    metadata[PARATRANZ_CONTEXT_ORDER_METADATA] = dict(projected.metadata)[PARATRANZ_CONTEXT_ORDER_METADATA]
    return replace(actual, context=projected.context, metadata=tuple(metadata.items()))


def path_component(value: str, fallback: str) -> str:
    """Sanitize one filesystem component, preserving plugin extensions on truncation."""
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")
    if not value:
        return fallback
    if len(value) > 100:
        stem, dot, suffix = value.rpartition(".")
        value = (stem[:85] + "_" + _digest(value) + dot + suffix[:8]) if dot else value[:88] + "_" + _digest(value)
    return value


def _quest(entry: TranslationEntry) -> str | None:
    context, _ = parse_ordered_context(entry.context)
    base, _, quest = (context or "").partition("|")
    if base.split(":", 1)[0] not in {"INFO", "DIAL"}:
        return None
    return quest.upper() if _FORM_ID.fullmatch(quest) else quest


def _quest_titles(entries):
    titles = defaultdict(set)
    for entry in entries:
        context, _ = parse_ordered_context(entry.context)
        if context != "QUST:FULL" or not entry.original.strip():
            continue
        form_id = (entry.form_id_with_plugin or "").partition("|")[0]
        if not _FORM_ID.fullmatch(form_id):
            match = _KEY_FORM_ID.fullmatch(entry.identity.local_key)
            form_id = match[1] if match else ""
        if form_id:
            titles[form_id.upper()].add(entry.original)
    return {quest: next(iter(names)) for quest, names in titles.items() if len(names) == 1}


def _dialogue_filenames(quests, titles):
    labels = {}
    for quest in quests:
        label = titles.get(quest, quest or "未关联任务")
        labels[quest] = path_component(label, quest or "未关联任务")[:80].rstrip(" .")
    suffixes = {quest: quest if _FORM_ID.fullmatch(quest) else _digest(quest) for quest in quests}
    suffix_counts = Counter(suffixes.values())
    for quest, suffix in tuple(suffixes.items()):
        if suffix_counts[suffix] > 1:
            suffixes[quest] = "x" + quest.encode("utf-8").hex()
    names = dict(labels)
    while True:
        counts = Counter(name.casefold() for name in names.values())
        collisions = [quest for quest, name in names.items() if counts[name.casefold()] > 1]
        if not collisions:
            break
        # Distinct underscore-free suffixes distinguish all generated names.
        # Only a literal title (bounded to 80 chars) can shadow one; each round
        # grows that name until no literal title can shadow it again.
        for quest in collisions:
            names[quest] += "_" + suffixes[quest]
    return {quest: f"任务/对话_[{name}].json" for quest, name in names.items()}


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:10]
