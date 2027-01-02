"""View snapshots stay local to the launching window and never commit an editor."""

from concurrent.futures import ThreadPoolExecutor
import json

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QInputMethodEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QLineEdit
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
from transbridge.ui.workbench.external_control.port import WindowPort
from transbridge.ui.workbench.external_control.state_reader import StateReader
from transbridge.ui.workbench.translation_table_columns import COL_INDEX, COL_TRANSLATION

pytestmark = pytest.mark.integration


@pytest.fixture
def opened(tmp_path, monkeypatch):
    app = _application(monkeypatch)
    root = tmp_path / "data"
    database, _ = _create_batch_project(root, tmp_path)
    with _workbench(root, app) as (host, coordinator, services):
        preview = host.workbench.preview
        reader = StateReader(host.context, preview)
        assert reader.describe()["error"] == "" and not reader.describe()["project_id"]
        failures = _begin_open(host, coordinator, database)
        assert reader.describe()["error"] and not reader.binding().available
        _wait_until(app, lambda: host.project_open_worker is None)
        assert not failures
        _wait_until(app, reader.ready)
        assert reader.describe()["error"] == ""
        yield app, host.context, preview, reader, services.gui_project_commands


def test_frozen_selection_uses_all_selected_rows_and_never_uses_labels(opened):
    app, context, preview, reader, commands = opened
    table = preview.workbench_surface.table
    label_keys = {table.entry_at_row(row).identity: {"tag"} for row in range(10)}
    assert commands.replace_labels(label_keys, {"tag": {"name": "Tag"}}, _CONTEXT, only_listed=True).is_success
    _wait_until(app, reader.ready)
    assert reader.selection() == ()
    description = reader.describe()
    table.select_rows((0, 250, 599))
    launch = reader.freeze_selection()
    assert len(launch) == 3 and reader.describe() == description
    assert launch[:] == preview.selected_row_entry_keys()
    grant = Grant(reader.binding(), launch)
    port = WindowPort(grant, ctx=context, state=reader, navigation=None, results=None, dispatch=GuiDispatch())
    state = port.snapshot(grant.check)
    assert state["scope"] == "source" and not state["partial"]
    assert state["count"] == 600 and state["selected_count"] == 3
    version = reader.view_revision()
    revision = reader.revision()
    assert table.model().setData(table.model().index(0, COL_TRANSLATION), "unsaved", Qt.ItemDataRole.EditRole)
    _wait_until(app, reader.ready)
    assert reader.snapshot()["dirty"] and reader.revision() != revision
    assert context.collection.get(launch[0]).translation == "unsaved"
    table.clearSelection()
    table.select_rows(range(10, 15))
    assert len(reader.selection()) == 5
    assert reader.view_revision() > version
    assert port.snapshot(grant.check)["selected_count"] == 5
    assert tuple(port.keys("launch", grant.check)) == launch[:]
    assert tuple(port.keys("selection", grant.check)) == reader.selection()
    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
        port.snapshot(grant.check, expected_view=version)

    before_sort = reader.freeze_filtered()
    table.scope_sort_requested.emit(COL_INDEX, True)
    _wait_until(app, reader.ready)
    assert reader.filtered()[0] == launch[-1]
    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(tuple, launch).result() == (before_sort[0], before_sort[250], before_sort[-1])


def test_reject_pending_query_and_distinguish_zero_results(opened):
    app, context, preview, reader, _ = opened
    grant = Grant(reader.binding(), reader.freeze_selection())
    port = WindowPort(grant, ctx=context, state=reader, navigation=None, results=None, dispatch=GuiDispatch())
    revision = reader.view_revision()
    field = preview.workbench_surface.filters_view.search_all
    field.setText("not present")
    assert reader.view_revision() > revision
    pending = port.snapshot(grant.check)
    assert not pending["ready"] and pending["count"] is None and pending["selected_count"] is None
    with pytest.raises(WorkbenchError, match="QUERY_PENDING"):
        reader.freeze_filtered()
    _wait_until(app, reader.ready)
    assert reader.filtered() == reader.selection() == ()
    empty = port.snapshot(grant.check)
    assert empty["ready"] and empty["count"] == empty["selected_count"] == 0 and empty["focus"] is None


def test_inline_composition_exposes_occupancy_only(opened):
    app, context, preview, reader, _ = opened
    table = preview.workbench_surface.table
    table.setCurrentIndex(table.model().index(0, COL_TRANSLATION))
    table.setFocus()
    QTest.keyClick(table, Qt.Key.Key_F2)
    app.processEvents()
    editor = table.findChild(QLineEdit)
    QTest.keyClicks(editor, "private draft")
    app.sendEvent(editor, QInputMethodEvent("han", []))
    key = table.entry_at_row(0).identity
    assert reader.editing() == {key}
    assert reader.focus() == key
    assert "private draft" not in json.dumps(reader.snapshot())
    assert context.collection.get(key).translation == ""
    assert editor.text() == "private draft" and editor.hasFocus()
    assert not context.dirty
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    assert reader.editing() == frozenset()


def test_failed_inline_commit_remains_occupied_until_recovery(opened, monkeypatch):
    _, context, preview, reader, _ = opened
    edits = preview.workbench_surface.inline_edits
    table = preview.workbench_surface.table
    entry = table.entry_at_row(0)

    def fail(*_, **_options):
        raise RuntimeError("commit failed")

    monkeypatch.setattr(context, "update_projected_entry", fail)
    edits.edit_requested(entry, "private recovery", 0)
    assert reader.editing() == {entry.identity}
    assert "private recovery" not in json.dumps(reader.snapshot())
    assert edits.view.text.toPlainText() == "private recovery"
    edits.discard()
    assert not reader.editing() and not context.dirty


def test_dialogue_editor_reports_active_and_parked_drafts_without_disclosing_text(opened):
    app, context, preview, _, _ = opened
    workers = []
    dialogue = DialogueEditorController(context, preview, preview, workers)
    try:
        reader = StateReader(context, preview, dialogue=dialogue)
        first, second = reader.filtered()[:2]
        dialogue.open_entry(first)
        assert reader.editing() == {first}
        dialogue.view.translation.setPlainText("private pending")
        dialogue.open_entry(second)
        assert reader.editing() == {first, second}
        assert "private pending" not in json.dumps(reader.snapshot())
        assert not context.dirty
    finally:
        dialogue.close()
        _wait_until(app, lambda: all(worker.isFinished() for worker in workers))


def test_revocation_is_synchronous_and_not_undone_by_returning_to_the_same_source(opened):
    app, context, preview, reader, _ = opened
    grant = Grant(reader.binding(), reader.freeze_selection())
    detach = reader.observe(grant.revoked.set)
    source = context.active_key
    context.activate_slot(next(key for key in context.slots if key != source))
    context.activate_slot(source)
    assert grant.revoked.is_set()
    detach()
    _wait_until(app, reader.ready)
    expired = []
    reader.observe(lambda: expired.append("open"))
    token = context.begin_project_open()
    assert expired == ["open"]
    context.finish_project_open(token)
    reader.observe(lambda: expired.append("close"))
    preview.close()
    assert expired == ["open", "close"]
