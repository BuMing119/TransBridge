# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Apply small editor changes without discarding the Workbench table's view state."""

from dataclasses import dataclass, fields

from transbridge.application.workbench_filters import filter_entries
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.ui.project_labels import entry_label_key

_STABLE_FIELDS = tuple(
    field.name
    for field in fields(TranslationEntry)
    if field.compare and field.name not in {"translation", "stage", "revision", "provenance"}
)
_REFERENCE_STABLE_FIELDS = tuple(
    field.name
    for field in fields(TranslationEntry)
    if field.compare and field.name not in {"external_refs", "revision"}
)


@dataclass(frozen=True, slots=True)
class EntryRefresh:
    """Replacement entries and edits that may affect visible cells."""

    entries: list[TranslationEntry]
    filtered: tuple[TranslationEntry, ...]
    changes: tuple[tuple[TranslationEntry, TranslationEntry], ...]


def prepare_entry_refresh(
    previous, collection, *, rendered, entry_labels, filter_state, previous_filter_state
) -> EntryRefresh | None:
    """Return a bounded row patch only when the rendered membership remains valid."""
    entries = list(collection)
    if not entries or len(entries) != len(previous):
        return None
    changes = tuple((before, after) for before, after in zip(previous, entries, strict=True) if before != after)
    # Legacy in-place edits still need a full refresh, including non-entry UI state.
    if not changes:
        return None
    if all(
        all(getattr(before, name) == getattr(after, name) for name in _REFERENCE_STABLE_FIELDS)
        for before, after in changes
    ):
        if previous_filter_state != filter_state:
            return None
        indexed = {entry.identity: entry for entry in entries}
        return EntryRefresh(entries, tuple(indexed[entry.identity] for entry in rendered), ())
    if len(changes) > 64 or any(
        any(getattr(before, name) != getattr(after, name) for name in _STABLE_FIELDS) for before, after in changes
    ):
        return None
    filtered = tuple(filter_entries(entries, filter_state, entry_labels))
    if tuple(entry.identity for entry in filtered) != tuple(entry.identity for entry in rendered):
        return None
    ids = [entry_label_key(entry) for entry in filtered]
    if len(set(ids)) != len(ids):
        return None
    return EntryRefresh(entries, filtered, changes)
