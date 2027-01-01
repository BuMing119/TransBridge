"""Use the actual paged table, its filter worker, and the window's live row counts."""

from dataclasses import replace

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QInputMethodEvent
from PyQt6.QtTest import QSignalSpy, QTest
from PyQt6.QtWidgets import QApplication, QLineEdit
import pytest

from tests.integration.gui.test_project_paged_workbench import (
    _CONTEXT,
    _application,
    _begin_open,
    _create_batch_project,
    _wait_until,
    _workbench,
)
from transbridge.application.workbench_api.scopes import Grant
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.coordinators.workbench_dispatch import GuiDispatch
from transbridge.ui.dialogue.controller import DialogueEditorController
from transbridge.ui.workbench.external_control.navigation import Navigation
from transbridge.ui.workbench.external_control.port import WindowPort
from transbridge.ui.workbench.external_control.state_reader import StateReader
from transbridge.ui.workbench.resident_rows import ResidentTableRows
from transbridge.ui.workbench.translation_table_columns import COL_ORIGINAL, COL_TRANSLATION

pytestmark = pytest.mark.integration


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = _application(monkeypatch)
    root = tmp_path / "data"
    database, _variant = _create_batch_project(root, tmp_path)
    with _workbench(root, app) as (host, coordinator, services):
        failures = _begin_open(host, coordinator, database)
        _wait_until(app, lambda: host.project_open_worker is None)
        assert not failures
        preview = host.workbench.preview
        reader = StateReader(host.context, preview)
        _wait_until(app, reader.ready)
        navigation = Navigation(host.context, preview, reader)
        yield app, host, services, reader, navigation


def test_replace_validates_every_identity_then_focus_preserves_offscreen_selection(window, monkeypatch):
    app, host, _, reader, navigation = window
    table = host.workbench.preview.workbench_surface.table
    keys = reader.filtered()
    targets = keys[4], keys[210], keys[415], keys[-1]
    navigation.select((keys[0],))
    changed = QSignalSpy(table.selectionModel().selectionChanged)
    navigation.select(targets)
    assert len(changed) == 1
    assert reader.selection() == targets

    navigation.focus(targets[-1])
    app.processEvents()
    assert reader.focus() == targets[-1]
    assert reader.selection() == targets
    assert table.viewport_rows()[1] == len(keys) - 1
    invalid = replace(keys[1], original="another original")
    with pytest.raises(WorkbenchError, match="ENTRY_OUTSIDE_FILTER"):
        navigation.select((keys[1], invalid))
    paging = host.workbench.preview.workbench_surface.paging
    with monkeypatch.context() as patch:
        source = paging.resident
        rows = ResidentTableRows.index((*source.entries, source.entries[1]))
        patch.setattr(paging, "resident", replace(source, rows=rows))
        with pytest.raises(WorkbenchError, match="ENTRY_CONFLICT"):
            navigation.select((keys[0], keys[1]))
    assert reader.selection() == targets
    assert len(changed) == 1

    navigation.select((keys[0],), mode="add")
    navigation.select((targets[1],), mode="remove")
    assert reader.selection() == (keys[0], targets[0], *targets[2:])
    navigation.select(())
    assert reader.selection() == ()
    navigation.focus(keys[2], select=True)
    assert reader.selection() == (keys[2],)
    assert not host.context.dirty


def test_filter_waits_for_install_and_counts_all_matches_regardless_of_launch_selection(window):
    app, host, services, reader, navigation = window
    keys = reader.filtered()
    targets = keys[10], keys[100], keys[200], keys[-1]
    result = services.gui_project_commands.replace_labels(
        {key: {"marked"} for key in targets}, {"marked": {"name": "Review", "color": "#1188cc"}}, _CONTEXT
    )
    assert result.is_success
    _wait_until(app, reader.ready)
    navigation.select(targets[:3])
    grant = Grant(reader.binding(), reader.freeze_selection())
    port = WindowPort(
        grant, ctx=host.context, state=reader, navigation=navigation, results=None, dispatch=GuiDispatch()
    )
    request = navigation.filter(labels=["Review"])
    assert not request.ready()
    with pytest.raises(WorkbenchError, match="QUERY_PENDING"):
        navigation.select(targets)
    _wait_until(app, request.ready)
    assert reader.filtered() == targets
    navigation.select(targets[:3])
    navigation.focus(targets[-1])
    view = port.snapshot(grant.check, expected_view=reader.view_revision())
    assert view["count"] == 4 and view["selected_count"] == 3 and not view["partial"]
    assert view["focus"] == targets[-1]
    navigation.focus(targets[0])
    with pytest.raises(WorkbenchError, match="ENTRY_OUTSIDE_FILTER"):
        navigation.focus(keys[0])
    assert reader.selection() == targets[:3]
    assert reader.focus() == targets[0]
    assert reader.filtered() == targets
    assert navigation.filter(clear=True).ready()
    assert reader.filtered() == keys


def test_search_takeover_cancels_the_old_query_even_during_debounce(window):
    app, host, _, reader, navigation = window
    surface = host.workbench.preview.workbench_surface
    request = navigation.filter(search_field="original", search_query="Original 2")
    surface.filters_view.search_original.setText("Original 5")
    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
        request.ready()
    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
        navigation.filter(clear=True)
    _wait_until(app, reader.ready)
    assert len(reader.filtered()) == 100
    assert surface.table.entry_at_row(0).original == "Original 500"
    request = navigation.filter(search_query="Original")
    surface.table.horizontalHeader().sectionClicked.emit(COL_ORIGINAL)
    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
        request.ready()
    _wait_until(app, reader.ready)
    with pytest.raises(WorkbenchError, match="INVALID_PARAMS"):
        navigation.filter(search_query="超" * (surface.filters_view.search_original.maxLength() + 1))
    assert surface.filters_view.search_original.text() == "Original"
    request = navigation.filter(search_query="Original 4")
    _wait_until(app, reader.ready)
    surface.table.select_rows((0, 3))
    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
        request.ready()
    assert surface.table.selected_row_spans() == ((0, 0), (3, 3))


def test_navigation_does_not_commit_or_interrupt_composition(window):
    app, host, _, reader, navigation = window
    table = host.workbench.preview.workbench_surface.table
    keys = reader.filtered()
    index = table.model().index(0, COL_TRANSLATION)
    table.setCurrentIndex(index)
    table.edit(index)
    _wait_until(app, lambda: isinstance(QApplication.focusWidget(), QLineEdit))
    editor = QApplication.focusWidget()
    assert table.isAncestorOf(editor)
    QTest.keyClicks(editor, "draft")
    app.sendEvent(editor, QInputMethodEvent("han", []))
    cursor = editor.inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle)
    with pytest.raises(WorkbenchError, match="ENTRY_EDITING"):
        navigation.focus(keys[-1])
    with pytest.raises(WorkbenchError, match="ENTRY_EDITING"):
        navigation.select((keys[-1],))
    with pytest.raises(WorkbenchError, match="ENTRY_EDITING"):
        navigation.filter(search_query="no result")
    assert editor.hasFocus()
    assert editor.inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle) == cursor
    assert editor.text() == "draft"
    assert not host.context.dirty
    QTest.keyClick(editor, Qt.Key.Key_Escape)


def test_recoverable_draft_and_open_dialogue_editor_block_navigation(window, monkeypatch):
    app, host, services, reader, navigation = window
    preview = host.workbench.preview
    surface = preview.workbench_surface
    first, second = reader.filtered()[:2]

    def reject(*_args, **_kwargs):
        raise OSError("test write error")

    with monkeypatch.context() as patch:
        patch.setattr(host.context, "update_projected_entry", reject)
        surface.inline_edits.edit_requested(surface.table.entry_at_row(0), "uncommitted", 0)
    try:
        with pytest.raises(WorkbenchError, match="ENTRY_EDITING"):
            navigation.focus(second)
        assert surface.inline_edits.view.text.toPlainText() == "uncommitted"
    finally:
        surface.inline_edits.discard()
    dialogue = DialogueEditorController(
        host.context, host.workbench, preview, host.workers, projection=services.project_projection
    )
    try:
        state = StateReader(host.context, preview, dialogue=dialogue)
        dialogue.open_entry(first)
        _wait_until(app, dialogue.view.translation.hasFocus)
        assert state.editing() == {first}
        with pytest.raises(WorkbenchError, match="ENTRY_EDITING"):
            Navigation(host.context, preview, state).select((second,))
        assert dialogue.view.translation.hasFocus()
        assert not host.context.dirty
    finally:
        dialogue.close()
