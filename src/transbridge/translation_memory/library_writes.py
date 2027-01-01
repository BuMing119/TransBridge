# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prepare eligible records and write them inside a dictionary transaction."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
import sqlite3
from typing import TYPE_CHECKING

from transbridge.application.io.stage_policy import DEFAULT_STAGE_POLICY
from transbridge.converter.translation_entry import TranslationEntry

from .library_matching import LibraryRecord, locate_entry

if TYPE_CHECKING:
    from transbridge.application.terminology_profiles.dictionary_projection import DictionaryTextProjection

_Scope = tuple[str, str, str]
_Checkpoint = Callable[[], None]
_UPSERT_RECORD = """
    INSERT INTO library_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT (game, source_locale, target_locale, library_name, locator, qualifier, source_mod_key)
    DO UPDATE SET original = excluded.original, translation = excluded.translation, source_mod = excluded.source_mod,
                  record_type = excluded.record_type, field = excluded.field, source_key = excluded.source_key,
                  native_form_id = excluded.native_form_id, editor_id = excluded.editor_id,
                  entry_stage = excluded.entry_stage
    WHERE (original, translation, source_mod, record_type, field, source_key, native_form_id, editor_id, entry_stage)
       <> (excluded.original, excluded.translation, excluded.source_mod, excluded.record_type, excluded.field,
           excluded.source_key, excluded.native_form_id, excluded.editor_id, excluded.entry_stage)
"""
_SELECT_PERSONAL = """
    SELECT locator, qualifier, original, translation, source_mod, source_mod_key, record_type, field,
           source_key, native_form_id, editor_id, entry_stage
    FROM library_records
    WHERE (game, source_locale, target_locale, library_name, locator, qualifier, source_mod_key)
        = (?, ?, ?, '', ?, ?, ?)
"""


@dataclass(frozen=True, slots=True)
class PersonalImportStats:
    """Counts for one committed file, including eligible aliases collapsed before writing."""

    eligible: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    protected: int = 0
    duplicates: int = 0


@dataclass(frozen=True, slots=True)
class CollectedRecords:
    records: dict[tuple[str, str], LibraryRecord]
    collisions: bool
    eligible: int


def collect_records(
    entries: Iterable[TranslationEntry],
    mod_id: str,
    checkpoint: _Checkpoint,
    *,
    detect_collisions: bool = False,
    projection: DictionaryTextProjection | None = None,
) -> CollectedRecords:
    records: dict[tuple[str, str], LibraryRecord] = {}
    seen: set[tuple[str, str]] | None = set() if detect_collisions else None
    collisions = False
    eligible_count = 0
    checkpoint()
    for entry in entries:
        checkpoint()
        if not entry.original.strip():
            continue
        eligible = bool(entry.translation.strip()) and DEFAULT_STAGE_POLICY.allows_tm_write(
            entry.stage, entry.translation, original=entry.original
        )
        if not eligible and seen is None:
            continue
        location = locate_entry(entry, mod_id)
        key = location.locator, entry.identity.original or ""
        if seen is not None:
            if key in seen:
                collisions = True
                seen = None
            else:
                seen.add(key)
        if eligible:
            translation = entry.translation
            if projection is not None:
                translation = projection.translate(entry, translation)
                if not translation:
                    # This eligible row wins over an earlier alias in source order.
                    # Preserve the stored sentence if its winning text cannot be projected.
                    records.pop(key, None)
                    continue
            eligible_count += 1
            records[key] = LibraryRecord.from_entry(entry, mod_id, location=location, translation=translation)
    checkpoint()
    return CollectedRecords(records, collisions, eligible_count)


def upsert_records(
    db: sqlite3.Connection, scope: _Scope, main: str, records: Iterable[LibraryRecord], checkpoint: _Checkpoint
) -> int:
    def rows():
        for record in records:
            checkpoint()
            yield (*scope, main, *record)

    before = db.total_changes
    db.executemany(_UPSERT_RECORD, rows())
    return db.total_changes - before


def import_personal_records(
    db: sqlite3.Connection,
    scope: _Scope,
    collected: CollectedRecords,
    *,
    overwrite: bool,
    checkpoint: _Checkpoint,
) -> PersonalImportStats:
    """Probe only the incoming primary keys under the same BEGIN IMMEDIATE that publishes them."""
    inserted = updated = unchanged = protected = 0
    for record in collected.records.values():
        checkpoint()
        key = (*scope, record.locator, record.qualifier, record.source_mod_key)
        previous = db.execute(_SELECT_PERSONAL, key).fetchone()
        if previous == record:
            unchanged += 1
            continue
        if previous is not None and not overwrite:
            protected += 1
            continue
        db.execute(_UPSERT_RECORD, (*scope, "", *record))
        if previous is None:
            inserted += 1
        else:
            updated += 1
    return PersonalImportStats(
        eligible=collected.eligible,
        inserted=inserted,
        updated=updated,
        unchanged=unchanged,
        protected=protected,
        duplicates=collected.eligible - len(collected.records),
    )
