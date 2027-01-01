from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPersistentModelIndex, Qt, QTimer
from PyQt6.QtWidgets import QApplication

from tests.ui.fixtures.current_editing import CurrentEditingProject
from transbridge.converter.translation_entry import (
    STAGE_QUESTIONABLE,
    STAGE_TRANSLATED,
    TranslationEntry,
)
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.ui import context as context_module
from transbridge.ui.workbench.step2 import Step2PreviewWidget
from transbridge.ui.workbench.translation_table import COL_CONTEXT, COL_TRANSLATION


class _Config:
    token = ""


_APP: QApplication | None = None


def _application() -> QApplication:
    global _APP
    _APP = QApplication.instance() or QApplication([])
    return _APP


def _entries(count: int) -> TranslationEntryCollection:
    return TranslationEntryCollection(
        TranslationEntry(str(index), f"key-{index:04d}", f"Original {index}", "", 0, "NPC_:FULL")
        for index in range(count)
    )


def _drain_render(app: QApplication, widget: Step2PreviewWidget, expected: int) -> None:
    deadline = time.monotonic() + 5
    while widget._table.rowCount() < expected and time.monotonic() < deadline:
        app.processEvents()


def test_large_collection_exposes_every_model_row_without_eager_cell_items(monkeypatch) -> None:
    app = _application()
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    widget = Step2PreviewWidget(context_module.AppContext())
    widget.resize(1_200, 800)
    widget.show()

    widget.refresh(_entries(1_200))
    app.processEvents()

    assert widget._table.rowCount() == 1_200
    assert not widget._table.has_pending_batch
    assert widget.get_filtered_count() == 1_200

    _drain_render(app, widget, 1_200)

    assert widget._table.rowCount() == 1_200
    assert widget.get_filtered_count() == 1_200


def test_locate_entry_selects_an_offscreen_model_row(monkeypatch) -> None:
    app = _application()
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    widget = Step2PreviewWidget(context_module.AppContext())
    widget.refresh(_entries(1_200))

    widget.locate_entry("1199")
    _drain_render(app, widget, 1_200)

    assert widget._table.rowCount() == 1_200
    assert widget._table.currentIndex().row() == 1_199


def test_closed_preview_keeps_its_last_rows_when_context_changes(monkeypatch) -> None:
    app = _application()
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    context = context_module.AppContext()
    widget = Step2PreviewWidget(context)
    original = _entries(4)
    context.collection_changed.emit(original)
    previous = tuple(widget._entries)
    assert previous == tuple(original)

    QTimer.singleShot(0, lambda: widget.refresh(None))
    widget.close()
    widget.close()
    context.collection_changed.emit(_entries(2))
    context.dirty_changed.emit()
    app.processEvents()

    assert tuple(widget._entries) == previous
    assert not widget._paging._viewport_timer.isActive()


def test_translation_edit_survives_synchronous_table_rebuild(monkeypatch) -> None:
    app = _application()
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    project = CurrentEditingProject(_entries(1))
    context = project.context
    widget = Step2PreviewWidget(context)
    widget.refresh(context.collection)
    app.processEvents()
    generation = widget._table.render_session.generation
    # Rebuild the table during publication, before the editing command returns.
    context.dirty_changed.connect(context.label_data_changed.emit)

    try:
        edited_item = widget._table.model().index(0, COL_TRANSLATION)
        widget._table.model().setData(edited_item, "Translated", Qt.ItemDataRole.EditRole)
        app.processEvents()

        assert widget._table.render_session.generation > generation
        current = context.collection.get_by_id("0")
        assert current.translation == "Translated"
        assert widget._table.entry_at_row(0) is current
        assert widget._table.model().index(0, COL_TRANSLATION).data(Qt.ItemDataRole.DisplayRole) == "Translated"
    finally:
        widget.close()
        project.close()


def test_translation_projection_update_does_not_restart_full_render(monkeypatch) -> None:
    app = _application()
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    project = CurrentEditingProject(_entries(1))
    context = project.context
    widget = Step2PreviewWidget(context)
    widget.refresh(context.collection)
    app.processEvents()
    generation = widget._table.render_session.generation

    try:
        widget._table.model().setData(
            widget._table.model().index(0, COL_TRANSLATION), "Translated", Qt.ItemDataRole.EditRole
        )
        app.processEvents()

        assert widget._table.render_session.generation == generation
        current = context.collection.get_by_id("0")
        assert current.translation == "Translated" and current.stage == STAGE_TRANSLATED
        assert current.revision.value == context.variant_revision == 1
        assert widget._table.model().index(0, COL_TRANSLATION).data(Qt.ItemDataRole.DisplayRole) == "Translated"
        assert widget._table.model().index(0, COL_CONTEXT).data(Qt.ItemDataRole.DisplayRole) == "NPC_:FULL"
        assert "已翻译" in widget._table.model().index(0, COL_CONTEXT).data(Qt.ItemDataRole.ToolTipRole)
    finally:
        widget.close()
        project.close()


def test_stage_change_updates_one_row_without_restarting_render(monkeypatch) -> None:
    app = _application()
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    project = CurrentEditingProject(_entries(3))
    collection = project.context.collection
    widget = Step2PreviewWidget(project.context)
    widget.refresh(collection)
    app.processEvents()
    table = widget._table
    entry = collection.get_by_id("1")
    generation = widget._table.render_session.generation
    row_indices = tuple(
        QPersistentModelIndex(table.model().index(1, column)) for column in range(table.model().columnCount())
    )
    resets = []
    table.model().modelReset.connect(lambda: resets.append(True))

    try:
        widget._on_stage_change(entry, STAGE_QUESTIONABLE)
        app.processEvents()

        assert widget._table.render_session.generation == generation
        assert all(index.isValid() for index in row_indices)
        assert tuple(table.model().index(1, column) for column in range(table.model().columnCount())) == row_indices
        assert resets == []
        assert project.context.collection.get(entry.identity).stage == STAGE_QUESTIONABLE
        assert entry.stage == 0
        persisted = next(row for row in project.aggregate.snapshot().entries if row.entry_key == entry.identity)
        assert persisted.stage.value == STAGE_QUESTIONABLE
        assert table.model().index(1, COL_CONTEXT).data(Qt.ItemDataRole.DisplayRole) == "NPC_:FULL"
        assert "有疑问" in table.model().index(1, COL_CONTEXT).data(Qt.ItemDataRole.ToolTipRole)
        assert widget._summary.needs_review == 1
    finally:
        widget.close()
        project.close()
