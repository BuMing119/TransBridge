# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Complete frontend rows for the active Workbench source and its display order."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace

from transbridge.application.io.identity import EntryKey
from transbridge.ui.project_labels import entry_label_key

from .filters_presenter import FiltersPresenter, FilterState
from .translation_table_sorting import ordered_source_rows


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class ResultScope:
    """Each published result set has its own identity, even with the same keys."""

    keys: frozenset[EntryKey]
    original_filter: FilterState
    original_sort: tuple[int | None, bool]


def _indexed_positions(keys):
    positions = {key: row for row, key in enumerate(keys)}
    if len(positions) == len(keys):
        return positions, frozenset()
    return positions, frozenset(key for key, count in Counter(keys).items() if count > 1)


@dataclass(frozen=True, slots=True)
class ResidentTableRows:
    entries: tuple
    identities: tuple
    keys: tuple[EntryKey, ...]
    positions: dict
    key_positions: dict
    ambiguous_ids: frozenset
    ambiguous_keys: frozenset[EntryKey]

    @classmethod
    def index(cls, entries):
        identities = tuple(entry_label_key(entry) for entry in entries)
        keys = tuple(entry.identity for entry in entries)
        positions, duplicates = _indexed_positions(identities)
        key_positions, ambiguous_keys = _indexed_positions(keys)
        return cls(entries, identities, keys, positions, key_positions, duplicates, ambiguous_keys)

    def get(self, row):
        return self.entries[row] if 0 <= row < len(self.entries) else None


@dataclass(frozen=True, slots=True)
class RangeResult:
    rows: ResidentTableRows
    labels: dict
    marked: tuple

    @property
    def entries(self):
        return self.rows.entries

    @property
    def identities(self):
        return self.rows.identities


def load_resident_rows(rows, cancelled):
    if cancelled.is_set():
        return None
    entries, labels, marked = [], {}, []
    for entry, key, membership in rows:
        if cancelled.is_set():
            return None
        entries.append(entry)
        if membership:
            labels[key] = membership
            marked.append(entry)
    if not cancelled.is_set():
        return RangeResult(ResidentTableRows.index(tuple(entries)), labels, tuple(marked))
    return None


def query_resident_rows(source, state, sort, cancelled, *, scope: ResultScope | None = None):
    def entries():
        if scope is None:
            positions = range(len(source.entries))
        else:
            index = source.rows.key_positions
            positions = sorted(
                index[key] for key in scope.keys if key in index and key not in source.rows.ambiguous_keys
            )
        for row in positions:
            if cancelled.is_set():
                return
            yield source.entries[row]

    filters = FiltersPresenter()
    filters.update(state)
    matched = filters.apply(entries(), source.labels)
    if cancelled.is_set():
        return None
    order = ordered_source_rows(matched, source.labels, *sort)
    return RangeResult(ResidentTableRows.index(tuple(matched[row] for row in order)), source.labels, source.marked)


def patch_resident_rows(source, changes):
    if changes is None:
        return None
    updated, labels = {}, None
    for state in changes:
        position = source.rows.key_positions.get(state.entry_key)
        if (position is None) != state.tombstone:
            return None
        if position is None:
            continue
        entry = source.entries[position]
        candidate = replace(
            entry,
            translation=state.translation,
            stage=state.stage.value,
            revision=state.revision,
            provenance=state.provenance,
            external_refs=state.external_refs,
        )
        if candidate != entry:
            updated[position] = candidate
        key = source.identities[position]
        if set(state.labels) != source.labels.get(key, set()):
            if labels is None:
                labels = dict(source.labels)
            if state.labels:
                labels[key] = set(state.labels)
            else:
                labels.pop(key, None)
    if not updated and labels is None:
        return source
    entries = list(source.entries)
    for position, entry in updated.items():
        entries[position] = entry
    labels = source.labels if labels is None else labels
    marked = tuple(entries[position] for position in sorted(source.rows.positions[key] for key in labels))
    return RangeResult(replace(source.rows, entries=tuple(entries)), labels, marked)
