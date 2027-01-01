# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Mutate test collections using the same revision checks as published edits."""

from collections.abc import Iterable, Mapping
from uuid import uuid4

from transbridge.application.contracts import RequestContext
from transbridge.application.io.identity import EntryKey, Provenance
from transbridge.application.io.mutation import FIELD_PERMISSIONS, ChangeSet, EntryPatch, MutationStatus
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection


def _current_entry(collection: TranslationEntryCollection, key: EntryKey) -> TranslationEntry:
    entry = collection.get(key)
    assert entry is not None, key
    return entry


def update_entries(
    collection: TranslationEntryCollection,
    edits: Iterable[tuple[TranslationEntry | EntryKey, Mapping[str, object]]],
) -> tuple[TranslationEntry, ...]:
    """Apply one batch to the current collection and return its replacement entries in input order."""
    patches = tuple(
        EntryPatch.create(target if isinstance(target, EntryKey) else target.identity, **fields)
        for target, fields in edits
    )
    if not patches:
        return ()
    run_id = uuid4().hex
    permissions = frozenset(FIELD_PERMISSIONS[name] for patch in patches for name, _ in patch.changes)
    context = RequestContext("test", run_id=run_id, permissions=permissions)
    revisions = tuple((patch.entry_key, _current_entry(collection, patch.entry_key).revision) for patch in patches)
    changes = ChangeSet(run_id, patches, revisions, Provenance(run_id, context.owner_id, "test"))
    result = collection.apply(changes, context)
    assert result.status is MutationStatus.APPLIED, result.diagnostics
    return tuple(_current_entry(collection, patch.entry_key) for patch in patches)


def update_entry(
    collection: TranslationEntryCollection, entry_or_key: TranslationEntry | EntryKey, **changes: object
) -> TranslationEntry:
    """Return the new entry. Any references held before the edit still refer to the prior revision."""
    return update_entries(collection, [(entry_or_key, changes)])[0]
