# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Own the entry editor window, optional task context, and draft lifetime."""

from __future__ import annotations

import logging

from PyQt6.QtCore import QEvent, QObject
from PyQt6.QtWidgets import QMessageBox

from transbridge.application.dialogue.index import (
    CONTEXT_RECORD_TYPES,
    DialogueIndex,
    build_dialogue_index,
    record_type,
    source_unavailable_reason,
)
from transbridge.application.dialogue.loading import DialogueIndexLoader
from transbridge.application.dialogue.record_fields import record_identity
from transbridge.application.io.identity import EntryKey
from transbridge.converter.translation_entry import STAGE_TRANSLATED
from transbridge.ui.project_rows import ProjectRowsCollection
from transbridge.ui.windowing import show_and_activate

from .consistency import synchronize_translation
from .dialog import EntryEditorDialog
from .editing import EntryDraft, content_scope, default_confirm_stage
from .index_delivery import IndexDelivery
from .index_state import IndexStructure
from .record_browser import RecordBrowser


def unavailable_reason(context) -> str | None:
    """Explain why the optional task tree is unavailable, not the text editor."""
    slot = context.active_slot
    if slot is None or context.collection is None:
        return "请先加载翻译内容。"
    format_id = slot.format_id
    for source in context.project_sources:
        if source.get("location") == context.active_key or source.get("source_id") == context.active_key:
            format_id = source.get("format_id") or format_id
            break
    return source_unavailable_reason(format_id=format_id, esp_path=slot.esp_path, eet_path=slot.eet_path)


class DialogueEditorController(QObject):
    def __init__(self, context, parent, preview, workers: list, *, projection=None) -> None:
        super().__init__(parent)
        self.context, self.preview = context, preview
        self._workers = workers
        self._projection = projection
        self._index_structure = IndexStructure()
        self._generation = 0
        self._closed = False
        self._index = DialogueIndex((), {})
        self._index_complete = False
        self._loader = DialogueIndexLoader()
        self._delivery = None
        self._node_identity = None
        self._scope = None
        self._quest = self._topic = self._row = 0
        self._drafts: dict[tuple, EntryDraft] = {}
        self._current: EntryDraft | None = None
        self._selected_key = None
        self._entry_keys = self._navigation_keys = ()
        self._session_keys = ()
        self._context_reason = ""
        self.dialog = EntryEditorDialog(parent, can_close=self.can_close)
        self.view = self.dialog.view
        self._records = RecordBrowser(self.view, workers)
        self._records.entry_requested.connect(self._display_entry)
        self._records.changed.connect(self._redisplay)
        self.view.quest_selected.connect(self.select_quest)
        self.view.topic_selected.connect(self.select_topic)
        self.view.entry_selected.connect(self.select_entry)
        self.view.draft_changed.connect(self.edit_text)
        self.view.apply_requested.connect(self.apply)
        self.view.confirm_requested.connect(self._confirm_current)
        self.view.stage_apply_requested.connect(self._apply_stage_action)
        self.view.save_only_requested.connect(self._save_only)
        self.view.discard_requested.connect(self.discard)
        self.view.move_requested.connect(self.move)
        self.dialog.dismissed.connect(self._dismissed)
        preview.entry_edit_requested.connect(self.open_entry)
        preview.installEventFilter(self)
        context.collection_changed.connect(self.refresh)
        context.variant_changed.connect(self._version_changed)
        self.refresh(context.collection)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if watched is self.preview and event.type() == QEvent.Type.EnabledChange:
            self.view.setEnabled(self.preview.isEnabled())
        return super().eventFilter(watched, event)

    def _version_changed(self, _variant) -> None:
        # Do not expose the old source under a newly activated Variant.
        self._cancel_index()
        self._generation += 1
        self._scope = None
        self._index_structure = IndexStructure()
        self._index = DialogueIndex((), {})
        self._index_complete = False
        self.preview.set_editable_entry_keys(())
        self._clear_selection("版本已切换，等待加载翻译内容。")

    def _clear_selection(self, message: str) -> None:
        self._records.reset()
        self._current = self._selected_key = None
        self._node_identity = None
        self._navigation_keys = ()
        self._session_keys = ()
        self.view.set_context_available(False)
        self.view.show_entries((), -1)
        self.view.show_entry(None, "")
        self.view.body.setEnabled(False)
        self.view.show_message(message)

    def refresh(self, _collection=None) -> None:
        if self._closed:
            return
        scope = content_scope(self.context)
        if scope != self._scope:
            self._clear_selection("内容已切换，请双击要编辑的词条。")
        self._scope = scope
        collection = self.context.collection
        slot = self.context.active_slot
        reason = unavailable_reason(self.context)
        if self._index_structure.source_changed(scope, slot, reason):
            self._cancel_index()
            self._generation += 1
            self._index = DialogueIndex((), {})
            self._index_complete = False
            self._entry_keys = ()
            self._context_reason = reason or "正在建立任务与话题索引…"
        self.preview.set_editable_entry_keys(() if collection is None else collection)
        self.view.source_label.setText("" if slot is None else f"当前内容：{slot.label}")
        self.dialog.setWindowTitle("词条编辑" if slot is None else f"词条编辑 — {slot.label}")
        if not collection:
            self._clear_selection("当前内容没有可编辑的词条。")
        # Popup activation only needs identity membership. Defer relationship
        # snapshots, navigation keys and model population until the editor is used.
        if not self.dialog.isVisible():
            return
        self._prepare_context()

    def _prepare_context(self) -> None:
        collection = self.context.collection
        paged = isinstance(collection, ProjectRowsCollection)
        reason = unavailable_reason(self.context)
        selected = None if collection is None or self._selected_key is None else collection.get(self._selected_key)
        task_entry = selected is not None and record_type(selected) in CONTEXT_RECORD_TYPES and not reason
        ordinary_record = (
            selected is not None and not reason and not task_entry and record_identity(selected) is not None
        )
        # A regular record only depends on the directory after index loading starts.
        track_structure = not ordinary_record or self._delivery is not None or self._index_complete
        rebuild = collection is not None and track_structure and self._index_structure.changed(collection)
        if rebuild:
            self._cancel_index()
            self._generation += 1
            self._index = DialogueIndex((), {})
            self._index_complete = False
            self._context_reason = reason or "正在建立任务与话题索引…"
            self._entry_keys = self._index_structure.keys
        if ordinary_record:
            self._session_keys = self._records.refresh_opening_keys(collection, self._session_keys, self.preview)
            self._display_entry(selected.identity)
            return
        if rebuild:
            if paged:
                removed = self._index_structure.removed_keys
                if removed is None:
                    self._session_keys = () if task_entry else self.preview.editor_navigation_keys()
                elif removed:
                    self._session_keys = tuple(key for key in self._session_keys if key not in removed)
            else:
                self._session_keys = tuple(key for key in self._session_keys if key in collection)
        if (
            paged
            and task_entry
            and (rebuild or self._delivery is not None)
            and selected.identity not in self._index.locations
        ):
            # Only cached pages and the clicked row participate in this first frame.
            # The revision-bound full-source iterator remains owned by the worker.
            available = {entry.identity: entry for entry in collection.visible_rows()}
            available[selected.identity] = selected
            self._index = build_dialogue_index(available.values())
            self._context_reason = "正在补全话题与场景记录…"
        if selected is not None:
            self._display_entry(self._selected_key)
        elif collection and self._node_identity is not None:
            location = self._selected_location()
            if not rebuild and location is not None:
                self._show_context(location)
            else:
                self.view.set_context_available(False, self._context_reason)
        else:
            self._clear_selection("请双击要编辑的词条。" if collection else "当前内容没有可编辑的词条。")
        if not rebuild or not collection or reason:
            return
        self._start_index_delivery(collection)

    def _start_index_delivery(self, collection, *, force: bool = False) -> None:
        if collection is None or unavailable_reason(self.context) or self._delivery is not None:
            return
        paged = isinstance(collection, ProjectRowsCollection)
        if force:
            self._index_structure.changed(collection)
            self._generation += 1
            self._context_reason = "正在建立任务与话题索引…"
            self._entry_keys = self._index_structure.keys
        generation, scope = self._generation, self._scope
        slot = self.context.active_slot
        # Paged iteration captures the current revision before handing the read to the worker.
        entries = iter(collection) if paged else tuple(collection)
        self._delivery = IndexDelivery(
            self._loader,
            entries,
            self,
            self._workers,
            generation,
            scope,
            plugin=slot.plugin,
            snapshot=slot.source_snapshot,
            reading_entries=getattr(slot, "reading_source_entries", None),
            load_snapshot=collection.freeze_native_template() if paged else None,
        )

    def _cancel_index(self):
        if self._delivery is not None:
            self._delivery.cancel()
            self._delivery = None

    def _loaded(self, generation, scope, index, *, complete=True) -> None:
        if self._closed or generation != self._generation or scope != content_scope(self.context):
            return
        if not complete and (self._index_complete or self._node_identity is not None):
            # A metadata preview cannot replace the final index or a selected scene.
            return
        self._index = index
        self._index_complete = complete
        self._context_reason = "" if complete else "正在补全话题与场景记录…"
        if self._selected_key is not None:
            self._display_entry(self._selected_key)
        elif (location := self._selected_location()) is not None:
            self._show_context(location)
        elif self._node_identity is not None:
            self._clear_selection("记录已被移除，请重新选择词条。")

    def _failed(self, generation, message) -> None:
        if not self._closed and generation == self._generation:
            self._index_structure = IndexStructure()
            self._index_structure.source_changed(
                self._scope, self.context.active_slot, unavailable_reason(self.context)
            )
            self._context_reason = f"任务索引建立失败：{message}。可继续编辑译文，重新选择内容后重试任务树。"
            if self._selected_key is not None:
                self._display_entry(self._selected_key)
            else:
                self.view.set_context_available(False, self._context_reason)

    def open_entry(self, key) -> None:
        if self._closed or not self.preview.isEnabled() or self._scope != content_scope(self.context):
            return
        collection = self.context.collection
        entry = None if collection is None else collection.get(key)
        if entry is None:
            return
        self._records.reset()
        self._records.bind_collection(collection)
        if record_type(entry) == "QUST":
            self._records.preferred = "record"
        self._node_identity = None
        self._selected_key = key
        task_entry = (
            isinstance(collection, ProjectRowsCollection)
            and unavailable_reason(self.context) is None
            and record_type(entry) in CONTEXT_RECORD_TYPES
        )
        self._session_keys = () if task_entry else self.preview.editor_navigation_keys()
        self._prepare_context()
        show_and_activate(self.dialog)
        self.view.translation.setFocus()

    def _redisplay(self) -> None:
        if not self._closed and self.dialog.isVisible() and self._selected_key is not None:
            self._display_entry(self._selected_key)

    def _display_entry(self, key) -> None:
        collection = self.context.collection
        entry = None if collection is None else collection.get(key)
        if entry is None:
            self._clear_selection("词条已被移除，请重新选择。")
            return
        self.view.body.setEnabled(True)
        self.view.show_message("")
        location = self._selected_location(key) or self._index.locations.get(key)
        plugin = unavailable_reason(self.context) is None
        record = record_identity(entry) if plugin else None
        self.view.set_record_available(record is not None)
        waiting_for_dialogue = False
        if record is not None and self._records.preferred == "dialogue" and location is None:
            if self._index.quests:
                quest = self._quest if 0 <= self._quest < len(self._index.quests) else 0
                topics = self._index.quests[quest].topics
                topic = self._topic if 0 <= self._topic < len(topics) else 0
                self._show_context((quest, topic, 0))
                return
            if self._index_complete:
                self._records.preferred = "record"
            else:
                waiting_for_dialogue = True
                if self._delivery is None:
                    self._start_index_delivery(collection, force=True)
        if (
            record is not None
            and not waiting_for_dialogue
            and (self._records.preferred == "record" or location is None)
        ):
            task_record = record.signature in CONTEXT_RECORD_TYPES
            self.view.set_context_available(
                location is not None,
                self._context_reason if task_record else "",
                show_reason=task_record and location is None,
                tab_visible=not self._index_complete or bool(self._index.quests),
            )
            keys = self._records.present(collection, entry, record, self._scope)
            self._navigation_keys = keys if len(keys) > 1 or key not in self._session_keys else self._session_keys
            self._edit_entry(entry, record_scope=len(keys) > 1)
            if self._records.pending:
                self.view.previous_button.setEnabled(False)
                self.view.next_button.setEnabled(False)
                self.view.apply_next_button.setEnabled(False)
                self.view.confirm_menu_button.setEnabled(False)
        elif location is not None and plugin:
            self._show_context(location)
        else:
            self._navigation_keys = self._session_keys or self._entry_keys
            if key not in self._navigation_keys:
                self._navigation_keys = (key,)
            self.view.set_context_available(
                False, self._context_reason, show_reason=waiting_for_dialogue, tab_visible=waiting_for_dialogue
            )
            if waiting_for_dialogue:
                self.view.set_browse_mode("dialogue")
            self.view.show_entries((entry,), 0)
            self.select_entry(0)

    def _selected_location(self, key=None):
        if self._node_identity is None:
            return None
        for quest_row, quest in enumerate(self._index.quests):
            for topic_row, topic in enumerate(quest.topics):
                if topic.identity == self._node_identity and (key is None or key in topic.entries):
                    return quest_row, topic_row, 0 if key is None else topic.entries.index(key)
        return None

    def _show_context(self, location) -> None:
        quest, topic, row = location
        self.view.body.setEnabled(True)
        self.view.set_context_available(True, self._context_reason)
        self.view.set_browse_mode("dialogue")
        self.view.show_quests(self._index, quest)
        self.select_quest(quest, topic, row)

    def select_quest(self, quest: int, topic: int = 0, row: int = 0) -> None:
        if not 0 <= quest < len(self._index.quests) or unavailable_reason(self.context):
            return
        self._quest = quest
        selected = self._index.quests[quest]
        self.view.show_quest(selected, topic)
        self.select_topic(topic, row)

    def select_topic(self, topic: int, row: int = 0) -> None:
        if not 0 <= self._quest < len(self._index.quests) or unavailable_reason(self.context):
            return
        quest = self._index.quests[self._quest]
        if not 0 <= topic < len(quest.topics):
            return
        self._topic = topic
        selected = quest.topics[topic]
        self._node_identity = selected.identity
        self._navigation_keys = (
            selected.entries
            if selected.kind == "SCEN"
            else tuple(dict.fromkeys(key for item in quest.topics if item.kind != "SCEN" for key in item.entries))
        )
        collection = self.context.collection
        entries = tuple(entry for key in selected.entries if (entry := collection.get(key)) is not None)
        self.view.show_entries(entries, row)
        if entries:
            self.view.show_message(f"{selected.label} · {len(entries)} 条关联词条")
            self.select_entry(row)
        else:
            self._current = self._selected_key = None
            self.view.set_record_available(False)
            self.view.show_entry(None, "")
            self._show_draft_state()
            self.view.show_message(f"{selected.label} 没有关联的可翻译词条。")

    def select_entry(self, row: int) -> None:
        entries = self.view.table_model.entries
        if not 0 <= row < len(entries):
            return
        self._row = row
        entry = entries[row]
        self.view.set_record_available(unavailable_reason(self.context) is None and record_identity(entry) is not None)
        self._edit_entry(entry)

    def _edit_entry(self, entry, *, record_scope=False) -> None:
        self._selected_key = entry.identity
        self._current = self._drafts.get((self._scope, entry.identity)) or EntryDraft.capture(self.context, entry)
        self.view.show_entry(entry, self._current.text)
        self._show_draft_state()
        position = self._navigation_keys.index(entry.identity)
        self.view.previous_button.setEnabled(position > 0)
        self.view.next_button.setEnabled(position < len(self._navigation_keys) - 1)
        self.view.apply_next_button.setEnabled(True)
        self.view.confirm_menu_button.setEnabled(True)
        self.view.show_navigation(
            position,
            len(self._navigation_keys),
            self.view.browsing_mode == "dialogue" and self.view.context_panel.isEnabled(),
            scope="当前记录" if record_scope else None,
        )

    def editing_keys(self) -> frozenset[EntryKey]:
        """Include the active row even before an IME composition changes its text."""
        active = content_scope(self.context)
        keys = {key for scope, key in self._drafts if scope == active}
        if self._current is not None and self._current.scope == active and self.dialog.isVisible():
            keys.add(self._current.before.entry_key)
        return frozenset(keys)

    def edit_text(self, text: str) -> None:
        if self._current is None:
            return
        self._current.text = text
        key = (self._current.scope, self._current.before.entry_key)
        if self._current.changed:
            self._drafts[key] = self._current
        else:
            self._drafts.pop(key, None)
        self._show_draft_state()

    def _show_draft_state(self) -> None:
        self.view.show_draft_state(bool(self._current and self._current.changed), len(self._drafts))

    def move(self, delta: int) -> None:
        if self._current is None:
            return
        position = self._navigation_keys.index(self._selected_key) + delta
        if 0 <= position < len(self._navigation_keys):
            self._display_entry(self._navigation_keys[position])
            self.view.translation.setFocus()

    def _confirm_current(self) -> None:
        advance = self.view.auto_advance_enabled
        self.apply(advance=advance, auto_stage=True, close_if_last=advance)

    def _apply_stage_action(self, target_stage: int, advance_override) -> None:
        advance = self.view.auto_advance_enabled if advance_override is None else bool(advance_override)
        self.apply(advance=advance, target_stage=target_stage, close_if_last=advance)

    def _save_only(self) -> None:
        if self._current is None:
            return
        self.apply(
            advance=False,
            target_stage=self._current.before.stage,
            auto_stage=False,
            close_if_last=False,
        )

    def apply(
        self,
        advance: bool = False,
        *,
        target_stage: int | None = None,
        auto_stage: bool = False,
        close_if_last: bool = True,
    ) -> None:
        draft = self._current
        if draft is None or not self.preview.isEnabled():
            return
        effective_stage = target_stage
        if effective_stage is None and auto_stage:
            effective_stage = default_confirm_stage(draft.before.stage)
        if effective_stage == STAGE_TRANSLATED and not draft.text.strip():
            self.view.show_message("译文为空，无法标记为已翻译。请输入译文后再确认。", error=True)
            self.view.translation.setFocus()
            return
        position = self._navigation_keys.index(self._selected_key)
        next_key = (
            self._navigation_keys[position + 1] if advance and position + 1 < len(self._navigation_keys) else None
        )
        changed = draft.changed
        try:
            error = draft.commit(self.context, projection=self._projection, target_stage=effective_stage)
        except Exception:
            logging.getLogger(__name__).exception("Entry draft commit failed")
            error = "未能应用译文，草稿已保留。请核对后重试。"
        if error:
            self.view.show_message(error, error=True)
            self.view.translation.setFocus()
            return
        self.view.show_message("", error=True)
        self._drafts.pop((draft.scope, draft.before.entry_key), None)
        if content_scope(self.context) != draft.scope:
            return
        self._display_entry(draft.before.entry_key)
        if changed:
            try:
                error = synchronize_translation(
                    self.context,
                    draft.before.entry_key,
                    draft.text,
                    self._drafts,
                    self.dialog,
                    projection=self._projection,
                )
            except Exception:
                logging.getLogger(__name__).exception("Translation synchronization failed")
                error = "当前译文已应用，但同步未完成。请核对其他词条的译文。"
            if error:
                self.view.show_message(error, error=True)
                self.view.translation.setFocus()
                return
        if content_scope(self.context) != draft.scope:
            return
        if next_key is not None:
            self._display_entry(next_key)
            self.view.translation.setFocus()
        elif close_if_last and self.dialog.close():
            self.preview.return_from_editor(draft.before.entry_key)
        else:
            self.view.translation.setFocus()

    def discard(self) -> None:
        if self._current is None:
            return
        key = self._current.before.entry_key
        self._drafts.pop((self._current.scope, key), None)
        self._display_entry(key)

    def can_close(self) -> bool:
        if not self._drafts:
            return True
        decision = QMessageBox.warning(
            self.dialog,
            "仍有未应用的译文草稿",
            f"有 {len(self._drafts)} 条草稿尚未应用到工程。关闭将丢弃这些草稿。\n"
            "选择取消可返回编辑，已应用的译文仍由工程保存。",
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if decision != QMessageBox.StandardButton.Discard:
            return False
        return True

    def _dismissed(self) -> None:
        self._drafts.clear()
        self._clear_selection("请双击要编辑的词条。")

    def close(self) -> None:
        if self._closed:
            return
        self._cancel_index()
        self._closed = True
        self._records.reset()
        self._generation += 1
        self.dialog.hide()
        self.context.collection_changed.disconnect(self.refresh)
        self.context.variant_changed.disconnect(self._version_changed)
        self.preview.entry_edit_requested.disconnect(self.open_entry)
        self.preview.removeEventFilter(self)
