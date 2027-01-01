# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Atomic translation-stage updates for a captured Workbench selection."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from PyQt6.QtWidgets import QWidget

from transbridge.application.io.identity import EntryKey
from transbridge.application.workbench_edits import changed_entry_states, stage_edit
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.ui.context import AppContext
from transbridge.ui.project_rows import ProjectRowsCollection
from transbridge.ui.workbench.entry_action_scope import resolve_entry_action_scope
from transbridge.ui.workbench.entry_state_commit import EntryStateCommit


@dataclass(frozen=True, slots=True)
class TranslationStageChange:
    entry: TranslationEntry
    previous_stage: int


class TranslationStageAction:
    """Commit one stage change for either the clicked row or its selected scope."""

    def __init__(
        self,
        context: AppContext,
        clicked_entry: TranslationEntry,
        stage: int,
        *,
        entries: Iterable[TranslationEntry],
        selected_ids: Iterable[str | EntryKey],
        parent: QWidget,
    ) -> None:
        scope = resolve_entry_action_scope(clicked_entry, entries, selected_ids)
        self._changes = {
            entry.identity: (entry, edit) for entry in scope if (edit := stage_edit(entry.snapshot(), stage)).changed
        }
        self._context = context
        self._commit = EntryStateCommit(context, parent)
        self._collection = context.collection

    def _entries_unchanged(self) -> bool:
        if isinstance(self._collection, ProjectRowsCollection):
            # A row outside the preview could otherwise trigger one SQLite read per key.
            projection = self._context.entry_projection(self._changes)
            return all(projection.matches(edit.before, entry) for entry, edit in self._changes.values())
        return self._collection is not None and all(
            self._collection.snapshot(key) == edit.before for key, (_, edit) in self._changes.items()
        )

    def commit(self) -> bool:
        """Publish the batch once. Projection subscribers update their own rows."""
        if not self._changes:
            return False
        return self._commit.apply(
            changed_entry_states(edit for _, edit in self._changes.values()),
            entries_unchanged=self._entries_unchanged,
            title="翻译状态修改失败",
            unchanged="当前显示的翻译状态未改变。",
        )

    def run(self) -> tuple[TranslationStageChange, ...]:
        """Return the committed rows for callers needing a synchronous diff."""
        return self.current_changes() if self.commit() else ()

    def current_changes(self, *, keys: Iterable[EntryKey] | None = None) -> tuple[TranslationStageChange, ...]:
        """Resolve new entries only if the caller needs them before its next refresh."""
        collection = self._context.collection
        if collection is None:
            return ()
        changes = self._changes if keys is None else {key: self._changes[key] for key in keys if key in self._changes}
        if isinstance(collection, ProjectRowsCollection):
            if collection is not self._collection:
                return ()
            projection = self._context.entry_projection(changes)
            current = (projection.entry(entry) for entry, _ in changes.values())
        else:
            current = (collection.get(key) for key in changes)
        return tuple(
            TranslationStageChange(entry, edit.before.stage)
            for entry, (_, edit) in zip(current, changes.values(), strict=True)
            if entry is not None
        )


__all__ = ["TranslationStageAction", "TranslationStageChange"]
