# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Small composition mixin for Story-07 Workbench workflow presentation."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from transbridge.application.projects.source_registry import select_workbench_source
from transbridge.ui.shell.action_catalog import IntentId
from transbridge.ui.workbench.workflow_presenter import WorkbenchContentKind


class WorkflowPresentationMixin:
    """Wire explicit Workbench views without adding business rules to Step2."""

    def _on_summary_filter_requested(self, key: str) -> None:
        state = self._summary.filter_state(key, self._filters_view.state())
        self.apply_filter_state(state.to_mapping())

    def _update_workflow_actions(self) -> None:
        has_context = bool(getattr(self._ctx, "project_name", None) or self._entries)
        content_kind = self._content_kind()
        states = self._workflow_presenter.actions(
            has_context=has_context,
            visible_entries=self._filtered_total,
            needs_review=self._summary.needs_review,
            write_supported=self._workflow_presenter.supports_write(content_kind),
            has_ai_content=bool(self._entries)
            or any(bool(slot.collection) for slot in getattr(self._ctx, "slots", {}).values()),
            has_write_content=bool(self._entries),
        )
        selected_count = len(self.selected_row_entry_ids())
        self._workflow_actions.set_scope_count(selected_count, filtered_count=self._filtered_total)
        self._workflow_actions.set_actions(states)
        if hasattr(self, "_selection_bar"):
            ai_state = next((item for item in states if item.intent_id is IntentId.TRANSLATION_AI), None)
            if not selected_count and self._selection_bar.isAncestorOf(QApplication.focusWidget()):
                self._table.setFocus(Qt.FocusReason.OtherFocusReason)
            self._selection_bar.update_selection(
                selected_count,
                ai_enabled=bool(ai_state and ai_state.enabled),
                edit_enabled=not self._table.terminology_profile_active,
            )
            if self._workflow_actions.status_view.parent() is not self._workflow_actions:
                has_reason = bool(self._workflow_actions._action_reason.full_text)
                self._workflow_actions.status_view.setVisible(selected_count == 0 and has_reason)

    def _on_table_selection_changed(self, *_args) -> None:
        self._update_workflow_actions()

    def _content_kind(self) -> WorkbenchContentKind:
        sources = getattr(self._ctx, "project_sources", ())
        if sources:
            source = select_workbench_source(sources)
            format_id = str(source.get("format_id") or "").lower()
            return self._workflow_presenter.content_kind(format_id)
        slot = getattr(self._ctx, "active_slot", None)
        if slot is not None:
            if getattr(slot, "plugin", None) is not None or getattr(slot, "esp_path", None):
                return WorkbenchContentKind.PLUGIN
            if getattr(slot, "strings_path", None):
                return WorkbenchContentKind.LOCALIZED_STRINGS
            if any(getattr(slot, name, None) for name in ("eet_path", "xt_path", "sst_path")):
                return WorkbenchContentKind.TRANSLATION_FILE
        return WorkbenchContentKind.GENERIC


__all__ = ["WorkflowPresentationMixin"]
