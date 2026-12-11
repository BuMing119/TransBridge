# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Shared source entry contract and stable DSD identity used by migration matching."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import NamedTuple

from transbridge.converter.dsd_metadata import dsd_conditions, dsd_quest_index, dsd_region_index
from transbridge.converter.translation_entry import TranslationEntry

from .identity import EntryKey, ExternalEntryRef


class MigrationImportError(ValueError):
    """Stable application diagnostic for a rejected migration draft."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class DsdKey(NamedTuple):
    form: str
    field: str
    index: int | None
    conditions: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ImportedEntry:
    identity: EntryKey | None
    legacy_id: str
    legacy_key: str
    translation: str
    stage: int
    external_refs: tuple[ExternalEntryRef, ...] = ()
    sst_key: tuple[int, str] | None = None
    original: str | None = None
    requires_original_match: bool = False
    dsd_key: DsdKey | None = None
    editor_id: str | None = None


def check_import_cancelled(cancellation: object | None) -> None:
    if cancellation is None:
        return
    state = getattr(cancellation, "is_cancelled", None)
    cancelled = bool(state() if callable(state) else state) if state is not None else False
    if not cancelled:
        is_set = getattr(cancellation, "is_set", None)
        cancelled = bool(is_set()) if callable(is_set) else False
    if cancelled:
        raise MigrationImportError("IMPORT_CANCELLED", "已取消导入翻译文件。")


def dsd_record_key(entry: TranslationEntry) -> DsdKey | None:
    if not entry.dsd_type or not entry.form_id_with_plugin:
        return None
    form_id, _, owner = entry.form_id_with_plugin.partition("|")
    digits = form_id.casefold().removeprefix("0x")
    if not owner or "|" in owner or not re.fullmatch("[0-9a-f]{1,8}", digits):
        return None
    # Once qualified by the defining plugin, only the local object ID
    # identifies the record (12 bits for a packed FE light ID, otherwise 24).
    value = int(digits, 16)
    local_id = value & (0xFFF if value >> 24 == 0xFE else 0xFFFFFF)
    index = entry.dsd_index
    if entry.dsd_type == "QUST CNAM":
        index = dsd_quest_index(entry)
    elif entry.dsd_type == "REGN RDMP":
        region_index = dsd_region_index(entry)
        index = index if region_index is None and index != 1 else region_index
    return DsdKey(
        f"{local_id:x}|{owner.casefold()}",
        entry.dsd_type,
        index,
        dsd_conditions(entry) or (),
    )
