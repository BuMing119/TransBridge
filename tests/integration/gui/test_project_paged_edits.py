"""Verify that Workbench gestures publish exact rows without per-row SQLite reads."""

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit, QMessageBox

from tests.integration.gui.test_project_paged_workbench import (
    _application,
    _begin_open,
    _create_batch_project,
    _wait_until,
    _workbench,
)
from transbridge.converter.translation_entry import STAGE_CHECKED, STAGE_UNTRANSLATED
from transbridge.ui.workbench.translation_table_columns import COL_TRANSLATION


def test_paged_inline_edit_and_batch_actions_follow_committed_revisions(tmp_path, monkeypatch):
    app = _application(monkeypatch)
    root = tmp_path / "data"
    database, _variant = _create_batch_project(root, tmp_path)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[-1]))
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    with _workbench(root, app) as (host, coordinator, services):
        failures = _begin_open(host, coordinator, database)
        _wait_until(app, lambda: host.project_open_worker is None)
        assert not failures
        preview = host.workbench.preview
        _wait_until(app, lambda: preview._paging.query_ready)
        table = preview._table
        table.scrollToBottom()
        index = table.model().index(599, COL_TRANSLATION)
        table.setCurrentIndex(index)
        table.edit(index)
        _wait_until(
            app,
            lambda: (
                isinstance(QApplication.focusWidget(), QLineEdit) and table.isAncestorOf(QApplication.focusWidget())
            ),
        )
        field = QApplication.focusWidget()
        field.selectAll()
        QTest.keyClicks(field, "tail")
        field.undo()
        assert not field.text() and not host.context.dirty
        field.redo()
        assert field.text() == "tail"
        QTest.keyClick(field, Qt.Key.Key_Return)
        app.processEvents()
        assert table.entry_at_row(599).translation == "tail"
        assert table.entry_at_row(599).revision.value == 1

        table.clearSelection()
        table.select_rows(range(500, 600))
        keys = preview.selected_row_entry_keys()
        assert len(keys) == 100
        collection = host.context.collection
        reads = []
        get = collection.get

        def record_get(key, **kwargs):
            reads.append(key)
            return get(key, **kwargs)

        monkeypatch.setattr(collection, "get", record_get)
        preview._on_bulk_stage_change(STAGE_CHECKED)
        assert not warnings and not reads
        assert preview.selected_row_entry_keys() == keys
        assert all(table.entry_at_row(i).stage == STAGE_CHECKED for i in range(500, 600))
        assert table.entry_at_row(599).translation == "tail"
        assert table.entry_at_row(599).revision.value == 2
        menu = preview._build_context_menu(599)
        next(action for action in menu.actions() if action.text() == "取消翻译").trigger()
        assert not warnings and not reads
        assert preview.selected_row_entry_keys() == keys
        assert table.entry_at_row(599).revision.value == host.context.variant_revision == 3
        pending = services.project_lifecycle.active.variant.snapshot().entries.pending()
        assert {state.entry_key for state in pending} == set(keys)
        assert all(state.stage.value == STAGE_UNTRANSLATED and not state.translation for state in pending)
        assert all(table.entry_at_row(i).stage == STAGE_UNTRANSLATED for i in range(500, 600))

        preview.apply_filter_state({"stage": [STAGE_UNTRANSLATED]})
        _wait_until(app, lambda: preview._paging.query_ready)
        table.clearSelection()
        table.select_rows((0, 599))
        preview._on_bulk_stage_change(STAGE_CHECKED)
        assert table.entry_at_row(0).stage == STAGE_CHECKED
        _wait_until(app, lambda: preview._paging.query_ready)
        assert len(preview.filtered_entries()) == table.rowCount() == 598
        assert all(entry.stage == STAGE_UNTRANSLATED for entry in preview.filtered_entries())
        assert not warnings and not reads
