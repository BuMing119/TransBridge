from __future__ import annotations

from dataclasses import replace
import os
import time
from types import MappingProxyType, SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit
import pytest

from tests.ui.fixtures.current_editing import CurrentEditingProject
from transbridge.converter.translation_entry import STAGE_TRANSLATED, TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.ui import context as context_module
from transbridge.ui.workbench.step2 import Step2PreviewWidget
from transbridge.ui.workbench.table_presenter import RenderSession
from transbridge.ui.workbench.translation_table import TranslationTable
from transbridge.ui.workbench.translation_table_columns import (
    COL_CHECK,
    COL_CONTEXT,
    COL_INDEX,
    COL_KEY,
    COL_MARK,
    COL_ORIGINAL,
    COL_TRANSLATION,
)
from transbridge.ui.workbench.translation_table_sorting import ordered_source_rows

_APP = QApplication.instance() or QApplication([])


def _entries(count: int) -> tuple[TranslationEntry, ...]:
    return tuple(
        TranslationEntry(str(index), f"key-{count - index:05d}", f"Original {index}", "", 0, "NPC_:FULL")
        for index in range(count)
    )


def _drain(table: TranslationTable) -> None:
    deadline = time.monotonic() + 10
    while table.has_pending_batch and time.monotonic() < deadline:
        _APP.processEvents()
    assert not table.has_pending_batch
    assert table.rowCount() == len(table.render_session.entries)


def _ids(table: TranslationTable) -> list[str]:
    return [table.model().index(row, COL_KEY).data(Qt.ItemDataRole.UserRole).id for row in range(table.rowCount())]


def _click(table: TranslationTable, column: int) -> None:
    header = table.horizontalHeader()
    position = QPoint(header.sectionViewportPosition(column) + header.sectionSize(column) // 2, header.height() // 2)
    QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=position)


@pytest.fixture
def table():
    view = TranslationTable(on_progress=lambda *_: None, on_batch=lambda: None)
    view.resize(1_200, 500)
    view.show()
    _APP.processEvents()
    yield view
    view.close_rendering()
    view.close()
    view.deleteLater()
    _APP.processEvents()


def test_project_replacement_discards_old_rows_and_can_be_superseded(table):
    old = _entries(12)
    table.start_render(RenderSession(1, 1, old), {}, {})
    table.selectRow(3)
    table.start_render(RenderSession(2, 2, _entries(600)), {}, {})
    assert table.rowCount() == 600
    assert not table.has_pending_batch
    latest = (TranslationEntry("latest", "new", "New original", "Final translation", 1, None),)
    table.start_render(RenderSession(3, 3, latest), {}, {})
    _drain(table)
    assert _ids(table) == ["latest"]
    assert table.model().index(0, COL_TRANSLATION).data(Qt.ItemDataRole.DisplayRole) == "Final translation"


def test_closing_view_clears_rows_without_a_late_render_callback(table):
    table.start_render(RenderSession(1, 1, _entries(600)), {}, {})
    assert table.rowCount() == 600
    assert not table.has_pending_batch
    table.close_rendering()
    _APP.processEvents()
    assert table.rowCount() == 0
    assert not table.has_pending_batch


def test_header_click_cycles_ascending_descending_default_without_source_mutation(table):
    entries = _entries(12)
    session = RenderSession(7, 42, entries)
    snapshot = [entry.to_dict() for entry in entries]
    table.start_render(session, {}, {})
    header = table.horizontalHeader()

    assert not header.isSortIndicatorShown()
    _click(table, COL_KEY)
    assert _ids(table) == [entry.id for entry in reversed(entries)]
    assert header.isSortIndicatorShown()
    assert header.sortIndicatorSection() == COL_KEY
    assert header.sortIndicatorOrder() == Qt.SortOrder.AscendingOrder
    assert table.model().index(0, COL_INDEX).data(Qt.ItemDataRole.DisplayRole) == "12"
    _click(table, COL_CHECK)
    assert header.sortIndicatorSection() == COL_KEY
    assert header.sortIndicatorOrder() == Qt.SortOrder.AscendingOrder
    assert _ids(table) == [entry.id for entry in reversed(entries)]

    _click(table, COL_KEY)
    assert _ids(table) == [entry.id for entry in entries]
    assert header.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder
    _click(table, COL_KEY)
    assert _ids(table) == [entry.id for entry in entries]
    assert not header.isSortIndicatorShown()
    assert table.render_session is session
    assert [entry.to_dict() for entry in entries] == snapshot
    assert not table.isSortingEnabled()  # The view owns its three-state sorting cycle.


def test_index_and_label_counts_sort_numerically(table):
    entries = _entries(12)
    labels = {entries[0].id: {str(i) for i in range(10)}, entries[1].id: {"a", "b"}}
    table.start_render(RenderSession(1, None, entries), labels, {})

    _click(table, COL_MARK)
    assert _ids(table) == [entry.id for entry in entries[2:]] + [entries[1].id, entries[0].id]
    _click(table, COL_MARK)
    assert _ids(table) == [entry.id for entry in entries]
    _click(table, COL_INDEX)
    assert [table.model().index(row, COL_INDEX).data(Qt.ItemDataRole.DisplayRole) for row in range(12)] == [
        str(i) for i in range(1, 13)
    ]
    _click(table, COL_INDEX)
    assert [table.model().index(row, COL_INDEX).data(Qt.ItemDataRole.DisplayRole) for row in range(12)] == [
        str(i) for i in range(12, 0, -1)
    ]


@pytest.mark.parametrize(
    "column,field", [(COL_KEY, "key"), (COL_ORIGINAL, "original"), (COL_TRANSLATION, "translation")]
)
def test_text_sort_uses_full_text_casefold_empty_values_and_stable_ties(column, field):
    prefix = "A" * 81
    values = [prefix + "z", prefix.lower() + "a", "", prefix + "A", "中文"]
    # Keys are immutable domain identities; a blank input key falls back to id.
    entries = tuple(
        TranslationEntry(
            str(index),
            value if field == "key" else str(index),
            value if field == "original" else "",
            value if field == "translation" else "",
            0,
            None,
        )
        for index, value in enumerate(values)
    )

    assert ordered_source_rows(entries, {}, column) == (2, 1, 3, 0, 4)
    assert ordered_source_rows(entries, {}, column, True) == (4, 0, 1, 3, 2)
    assert ordered_source_rows(entries, {}, None) == (0, 1, 2, 3, 4)


def test_context_sorts_category_then_numeric_stage():
    entries = tuple(
        replace(entry, context=context, stage=stage)
        for entry, (context, stage) in zip(
            _entries(4), [("NPC_:FULL", 2), ("INFO:NAM1|0001", 0), ("NPC_:FULL", 0), ("NPC_:FULL", 1)], strict=True
        )
    )
    from transbridge.ui.workbench.translation_cell_text import entry_field_code

    expected = tuple(sorted(range(4), key=lambda row: (entry_field_code(entries[row]).casefold(), entries[row].stage)))
    assert ordered_source_rows(entries, {}, COL_CONTEXT) == expected
    assert expected.index(1) < expected.index(2) < expected.index(3) < expected.index(0)


def test_sort_preserves_selection_outside_the_visible_viewport(table):
    entries = _entries(1_200)
    table.start_render(RenderSession(1, None, entries), {}, {})
    table.model().setData(table.model().index(10, COL_CHECK), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    _click(table, COL_KEY)
    assert table.rowCount() == len(entries)
    assert not table.has_pending_batch
    assert table.selected_entry_ids() == (entries[10].id,)
    assert _ids(table)[0] == entries[-1].id

    # The selected entry is outside the viewport. Repeated sorts must retain it.
    _click(table, COL_KEY)
    _click(table, COL_KEY)
    _click(table, COL_KEY)
    _drain(table)
    assert _ids(table) == [entry.id for entry in reversed(entries)]
    assert table.selected_entry_ids() == (entries[10].id,)
    selected_row = table.find_entry_row(10, entries[10].id)
    assert selected_row == len(entries) - 11
    assert table.model().index(selected_row, COL_CHECK).data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked


def test_sort_is_retained_across_filter_refresh_and_default_restores_filtered_source_order(table):
    entries = _entries(600)
    table.start_render(RenderSession(1, None, entries), {}, {})
    _click(table, COL_KEY)
    filtered = entries[::3]
    table.start_render(RenderSession(2, 12, filtered), {}, {})
    _drain(table)
    assert _ids(table) == [entry.id for entry in reversed(filtered)]

    _click(table, COL_KEY)
    _click(table, COL_KEY)
    assert _ids(table) == [entry.id for entry in filtered]
    _click(table, COL_CHECK)
    assert not table.horizontalHeader().isSortIndicatorShown()


def test_locate_and_refresh_entry_use_sorted_identity(table):
    entries = _entries(600)
    table.start_render(RenderSession(1, None, entries), {}, {})
    _click(table, COL_KEY)
    table.locate_entry(entries[0].id)
    _drain(table)
    assert table.currentIndex().row() == 599
    changed = replace(entries[0], translation="Changed", stage=STAGE_TRANSLATED)
    assert table.update_rendered_entry(changed, preferred_row=0) == 599
    assert table.model().index(599, COL_TRANSLATION).data(Qt.ItemDataRole.DisplayRole) == "Changed"
    assert "已翻译" in table.model().index(599, COL_CONTEXT).data(Qt.ItemDataRole.ToolTipRole)
    assert table.model().index(0, COL_TRANSLATION).data(Qt.ItemDataRole.DisplayRole) == "（无译文）"


def test_sort_preserves_all_selected_ids_and_current_entry(table):
    entries = _entries(1_000)
    table.start_render(RenderSession(1, None, entries), {}, {})
    _drain(table)
    table.setCurrentIndex(table.model().index(100, COL_TRANSLATION))
    table.selectAll()
    _click(table, COL_KEY)
    assert set(table.selected_entry_ids()) == {entry.id for entry in entries}
    _drain(table)
    assert len(table.selectionModel().selectedRows()) == len(entries)
    assert table.currentIndex().row() == 899
    assert table.verticalScrollBar().value() == 0


@pytest.mark.parametrize("clear_only", [False, True])
def test_new_selection_supersedes_restored_selection(table, clear_only):
    entries = _entries(1_000)
    table.start_render(RenderSession(1, None, entries), {}, {})
    _drain(table)
    table.selectAll()
    _click(table, COL_KEY)
    if clear_only:
        table.clearSelection()
    else:
        item = table.model().index(0, COL_KEY)
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualRect(item).center())
    _drain(table)
    assert table.selected_entry_ids() == (() if clear_only else (entries[-1].id,))


def test_sort_only_changes_view_and_edit_targets_correct_entry(monkeypatch):
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: SimpleNamespace(token=""))
    project = CurrentEditingProject(_entries(12))
    context = project.context
    widget = Step2PreviewWidget(context)
    collection = context.collection
    widget.refresh(collection)
    before = tuple(collection)
    filtered = widget.filtered_entries()
    changes = []
    context.collection_changed.connect(lambda *_: changes.append(True))
    try:
        _click(widget._table, COL_KEY)
        assert tuple(collection) == before
        assert widget.filtered_entries() is filtered
        assert changes == []
        model = widget._table.model()
        assert model.index(0, COL_KEY).data(Qt.ItemDataRole.UserRole) is before[-1]
        assert model.setData(model.index(0, COL_TRANSLATION), "译文", Qt.ItemDataRole.EditRole)
        current = context.collection.get(before[-1].identity)
        assert current.translation == "译文" and before[-1].translation == ""
        assert context.collection.get(before[0].identity).translation == ""
        assert model.index(0, COL_KEY).data(Qt.ItemDataRole.UserRole) is current
    finally:
        widget.close()
        project.close()
        widget.deleteLater()
        _APP.processEvents()


def test_large_sort_keeps_event_loop_responsive_and_closes_without_late_rows(table):
    table.start_render(RenderSession(1, None, _entries(10_000)), {}, {})
    heartbeat_rows = []
    QTimer.singleShot(0, lambda: heartbeat_rows.append(table.rowCount()))
    _click(table, COL_KEY)
    assert table.rowCount() == 10_000
    _APP.processEvents()
    assert heartbeat_rows == [10_000]
    table.close_rendering()
    _APP.processEvents()
    assert not table.has_pending_batch
    assert table.render_session.entries == ()


def test_clicking_header_commits_the_active_editor_before_reordering(monkeypatch):
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: SimpleNamespace(token=""))
    entries = _entries(3)
    project = CurrentEditingProject(entries)
    widget = Step2PreviewWidget(project.context)
    widget.resize(1_200, 700)
    widget.show()
    widget.refresh(TranslationEntryCollection(entries))
    _APP.processEvents()
    table = widget._table
    try:
        item = table.model().index(0, COL_TRANSLATION)
        table.setCurrentIndex(item)
        table.edit(item)
        editor = table.findChild(QLineEdit)
        assert editor is not None
        editor.setText("Edited before sort")
        _click(table, COL_KEY)
        _APP.processEvents()
        current = project.context.collection.get(entries[0].identity)
        assert current.translation == "Edited before sort" and entries[0].translation == ""
        assert table.model().index(2, COL_KEY).data(Qt.ItemDataRole.UserRole) is current
        assert table.model().index(2, COL_TRANSLATION).data(Qt.ItemDataRole.DisplayRole) == "Edited before sort"
    finally:
        widget.close()
        project.close()
        widget.deleteLater()
        _APP.processEvents()


def test_repeated_default_render_reuses_indices_and_looks_up_current_entries(table):
    class CountingRanks(dict):
        lookups = 0

        def get(self, key, default=None):
            self.lookups += 1
            return super().get(key, default)

    entries = _entries(12)
    keys = tuple(entry.identity for entry in reversed(entries))
    ranks = CountingRanks({key: rank for rank, key in enumerate(keys)})
    table.set_default_entry_order(keys, ranks=ranks, render=False)
    table.start_render(RenderSession(1, None, entries, ("fixture",)), {}, {})
    assert _ids(table) == [entry.id for entry in reversed(entries)]
    assert ranks.lookups == len(entries)
    order, row_lookup = table._display_order, table._entry_rows
    replaced = tuple(replace(entry, translation="fresh") for entry in entries)
    ranks.lookups = 0
    table.set_default_entry_order(keys, ranks=ranks, render=False)
    table.start_render(RenderSession(2, None, replaced, ("fixture",)), {}, {})
    assert ranks.lookups == 0
    assert table._display_order is order and table._entry_rows is row_lookup
    assert table.entry_at_row(0) is replaced[-1]
    assert table.model().index(0, COL_TRANSLATION).data() == "fresh"
    # Membership and source-position changes invalidate the index cache.
    filtered = replaced[::2]
    table.start_render(RenderSession(3, None, filtered, ("fixture",)), {}, {})
    assert _ids(table) == [entry.id for entry in reversed(filtered)]
    assert ranks.lookups == len(filtered)
    table.start_render(RenderSession(4, None, tuple(reversed(filtered)), ("fixture",)), {}, {})
    assert _ids(table) == [entry.id for entry in reversed(filtered)]
    assert ranks.lookups == 2 * len(filtered)
    added = TranslationEntry("added", "new-key", "New source", "fresh", 1, "NPC_:FULL")
    table.start_render(RenderSession(5, None, (*filtered, added), ("fixture",)), {}, {})
    assert _ids(table) == [entry.id for entry in reversed(filtered)] + [added.id]
    assert table.entry_at_row(len(filtered)) is added


def test_mutable_key_input_is_recaptured_and_legacy_row_labels_stay_current(table):
    entries = _entries(3)
    keys = [entry.identity for entry in entries]
    table.set_default_entry_order(keys, render=False)
    table.start_render(RenderSession(1, None, entries, ("fixture",)), {}, {})
    keys.reverse()
    table.set_default_entry_order(keys)
    assert _ids(table) == [entry.id for entry in reversed(entries)]
    # Exact domain identity can be retained while the legacy label id changes.
    replaced = (replace(entries[0], id="new-label-id"), *entries[1:])
    table.start_render(RenderSession(2, None, replaced, ("fixture",)), {}, {})
    assert table.find_entry_row(-1, "new-label-id") == 2
    assert table.find_entry_row(-1, entries[0].id) == -1
    assert table.entry_at_row(2) is replaced[0]


def test_prepared_source_indices_and_manual_ties_use_default_ranks(table):
    entries = _entries(6)
    keys = tuple(entry.identity for entry in reversed(entries))
    ranks = MappingProxyType({key: rank for rank, key in enumerate(keys)})
    source_keys = tuple(entry.identity for entry in entries)
    source_rows = tuple(reversed(range(len(entries))))
    table.start_render(RenderSession(1, None, entries), {}, {})
    table.set_default_entry_order(keys, ranks=ranks, source_keys=source_keys, source_rows=source_rows)
    assert table._sorting.default_ranks is ranks
    assert table._display_order is source_rows
    # Every translation ties; both directions must retain the default rank order.
    _click(table, COL_TRANSLATION)
    assert _ids(table) == [entry.id for entry in reversed(entries)]
    _click(table, COL_TRANSLATION)
    assert _ids(table) == [entry.id for entry in reversed(entries)]
    _click(table, COL_TRANSLATION)
    assert table._display_order is source_rows
    # Replacing the complete-source ranks must invalidate the prepared projection.
    table.set_default_entry_order(tuple(entry.identity for entry in entries))
    assert _ids(table) == [entry.id for entry in entries]


def test_repeated_manual_sort_reuses_indices_but_rechecks_in_place_values(table):
    entries = _entries(3)
    table.start_render(RenderSession(1, None, entries, ("fixture",)), {}, {})
    _click(table, COL_TRANSLATION)
    order = table._display_order
    replacement = tuple(replace(entry, stage=3) for entry in entries)
    table.start_render(RenderSession(2, None, replacement, ("fixture",)), {}, {})
    assert table._display_order is order
    assert table.entry_at_row(0) is replacement[0]
    with pytest.warns(DeprecationWarning, match=r"^Direct TranslationEntry\.translation mutation is deprecated"):
        replacement[0].translation = "zzz"
    table.start_render(RenderSession(3, None, replacement, ("fixture",)), {}, {})
    assert _ids(table) == [replacement[1].id, replacement[2].id, replacement[0].id]
    labels = {replacement[0].id: {"a"}}
    table.start_render(RenderSession(4, None, replacement, ("fixture",)), labels, {})
    _click(table, COL_MARK)
    assert _ids(table)[-1] == replacement[0].id
    labels[replacement[1].id] = {"a", "b"}
    table.start_render(RenderSession(5, None, replacement, ("fixture",)), labels, {})
    assert _ids(table)[-1] == replacement[1].id
