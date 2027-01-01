# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Confirmed, atomic translation clearing for a captured Workbench selection."""

from __future__ import annotations

from collections.abc import Iterable

from PyQt6.QtWidgets import QMessageBox, QWidget

from transbridge.application.io.identity import EntryKey
from transbridge.converter.translation_entry import STAGE_UNTRANSLATED, TranslationEntry
from transbridge.ui.context import AppContext
from transbridge.ui.workbench.entry_action_scope import resolve_entry_action_scope
from transbridge.ui.workbench.entry_state_commit import EntryStateCommit


class TranslationResetAction:
    """Own selection, confirmation and the commit boundary without retaining Qt items."""

    def __init__(
        self,
        context: AppContext,
        clicked_entry: TranslationEntry,
        *,
        entries: Iterable[TranslationEntry],
        selected_ids: Iterable[str | EntryKey],
        parent: QWidget,
    ) -> None:
        self._scope = resolve_entry_action_scope(clicked_entry, entries, selected_ids)
        self._entries = tuple(entry for entry in self._scope if entry.translation or entry.stage != STAGE_UNTRANSLATED)
        self._parent = parent
        self._commit = EntryStateCommit(context, parent)
        self._before_states = self._states()

    def _states(self) -> tuple[tuple[EntryKey, str, int], ...]:
        return tuple((entry.identity, entry.translation, entry.stage) for entry in self._entries)

    @property
    def scope(self) -> tuple[TranslationEntry, ...]:
        """Full captured selection, including entries that need no reset."""
        return self._scope

    @property
    def enabled(self) -> bool:
        return bool(self._entries)

    def run(self) -> bool:
        """Clear the captured scope only after confirmation and a successful commit."""
        if not self.enabled:
            return False
        decision = QMessageBox.question(
            self._parent,
            "取消翻译",
            f"将清空 {len(self._entries)} 条词条的译文，并将状态恢复为“未翻译”。\n"
            "原文和标签保持不变。清空译文后无法直接撤销，是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if decision != QMessageBox.StandardButton.Yes:
            return False
        return self._commit.apply(
            {key: ("", STAGE_UNTRANSLATED) for key, _, _ in self._before_states},
            entries_unchanged=lambda: self._states() == self._before_states,
            title="取消翻译失败",
            unchanged="当前显示的译文未改变。",
        )
