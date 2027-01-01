# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Source identity and detached inputs shared by desktop and assistant imports."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from transbridge.converter.translation_entry import TranslationEntry

from .migration_snapshot import detached_entries

TARGET_CHANGED = (
    "MIGRATION_TARGET_CHANGED: 工程或翻译版本已变化，请在工作台刷新后重新导入。若提示仍在，请重新打开工程。"
)


class MigrationTargetChanged(RuntimeError):
    """A captured target could no longer be read at the requested revision."""

    def __init__(self) -> None:
        super().__init__(TARGET_CHANGED)


@dataclass(frozen=True)
class MigrationTarget:
    slot: object
    collection: object
    revision: object
    entries: Iterable[TranslationEntry]
    paths: tuple
    strings_lookup: object
    source_snapshot: object
    check_source: Callable[[], bool] | None = None

    @classmethod
    def capture(cls, slot):
        collection = slot.collection
        revision = collection.collection_revision
        capture = getattr(collection, "capture_migration_rows", None)
        rows, check_source = capture() if capture is not None else (detached_entries(collection), None)
        return cls(
            slot,
            collection,
            revision,
            rows,
            _paths(slot),
            getattr(slot, "strings_lookup", None),
            getattr(slot, "source_snapshot", None),
            check_source,
        )

    def read_entries(self):
        if self.check_source is not None:
            return detached_entries(self.entries)
        return self.entries

    def is_current(self, context):
        if not (
            any(slot is self.slot for slot in context.slots.values())
            and self.slot.collection is self.collection
            and self.collection.collection_revision == self.revision
            and _paths(self.slot) == self.paths
            and getattr(self.slot, "strings_lookup", None) is self.strings_lookup
            and getattr(self.slot, "source_snapshot", None) is self.source_snapshot
        ):
            return False
        if self.check_source is not None:
            return self.check_source()
        return tuple(self.collection) == self.entries


def _paths(slot):
    return tuple(
        getattr(slot, field, None) for field in ("esp_path", "eet_path", "xt_path", "strings_path", "strings_lang")
    )
