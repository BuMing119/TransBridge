# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Own the preview's label projection and apply edits to the captured source."""

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QDialog, QInputDialog, QMenu, QMessageBox

from transbridge.application.workbench_labels import WorkbenchLabels
from transbridge.ui.project_labels import entry_label_key

from .entry_menu import populate_label_menu
from .labels_view import PRESET_COLORS, LabelManagerDialog


class PreviewLabels(QObject):
    changed = pyqtSignal()

    def __init__(self, context, paging, *, current_scope, theme_view, parent):
        super().__init__(parent)
        self._context = context
        self._paging = paging
        self._current_scope = current_scope
        self._theme_view = theme_view
        self._dialog_parent = parent
        self._commands = WorkbenchLabels(self._commit)
        self.library = {}
        self.assignments = {}

    def load_project(self):
        self.library = self._context.label_library
        self.assignments = self._context.entry_labels

    def load_page(self, assignments):
        self.assignments = assignments

    def retain_entries(self, entries):
        keys = {entry_label_key(entry) for entry in entries if entry.id}
        self.assignments = {key: labels for key, labels in self.assignments.items() if key in keys}

    def marked_entries(self, entries):
        if self._paging.collection is not None:
            return list(self._paging.marked_entries())
        by_key = {entry_label_key(entry): entry for entry in entries if entry.id}
        return [by_key[key] for key, labels in self.assignments.items() if labels and key in by_key]

    def snapshot(self):
        return WorkbenchLabels.copies(self.assignments, self.library)

    def menu_options(self, selected, displayed):
        targets = {entry_label_key(entry): entry.identity for entry in selected if entry.id}
        assignments = self._paging.selection_labels(self.assignments)
        memberships = (set(assignments.get(key, ())) for key in targets)
        common = next(memberships, set())
        for labels in memberships:
            common.intersection_update(labels)
        scope = self._current_scope()
        return {
            "label_library": self.library,
            "assigned_labels": common,
            "label_error": self._paging.label_target_error(targets, displayed),
            "on_label_toggle": lambda label_id, checked: self._toggle(scope, targets, label_id, checked),
            "on_manage_labels": lambda: self.manage(expected_scope=scope),
            "on_create_label": lambda: self._create(scope, targets),
        }

    def show_bulk_menu(self, anchor, selected, displayed):
        if not selected:
            return
        menu = QMenu(self._dialog_parent)
        populate_label_menu(menu, **self.menu_options(selected, displayed), hide_unavailable=True)
        try:
            menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
        finally:
            menu.deleteLater()

    def _current(self, scope):
        return not self._paging.closed and self._current_scope() == scope

    def manage(self, *, expected_scope=None):
        scope = self._current_scope() if expected_scope is None else expected_scope
        if not self._current(scope):
            return
        dialog = LabelManagerDialog(self.library, self._dialog_parent, theme_view=self._theme_view)
        if dialog.exec() != QDialog.DialogCode.Accepted or not self._current(scope):
            return
        library = dialog.get_label_library()
        removed = self.library.keys() - library.keys()
        assignments = {key: set(labels) - removed for key, labels in self.assignments.items()}
        if self._commit(assignments, library):
            self.assignments, self.library = assignments, library
            self.changed.emit()

    def _toggle(self, scope, targets, label_id, checked):
        if not self._current(scope):
            return
        assignments = self._commands.toggle_many(
            self._paging.selection_labels(self.assignments), self.library, targets, label_id, checked
        )
        if assignments is not None:
            self.assignments = assignments
            self.changed.emit()

    def _create(self, scope, targets):
        if not self._current(scope):
            return
        name, accepted = QInputDialog.getText(self._dialog_parent, "新建标签", "标签名称：")
        if not accepted or not name.strip() or not self._current(scope):
            return
        updated = self._commands.create_many(
            self._paging.selection_labels(self.assignments), self.library, targets, name.strip(), tuple(PRESET_COLORS)
        )
        if updated is not None:
            self.assignments, self.library = updated
            self.changed.emit()

    def _commit(self, assignments, library, exact_changes=None):
        if self._context.project_commands is None or self._context.runtime_context is None:
            QMessageBox.warning(self._dialog_parent, "标签未修改", "请先打开工程，再修改标签。")
            return False
        return self._context.replace_projected_labels(assignments, library, exact_changes=exact_changes).is_success
