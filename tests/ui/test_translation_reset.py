from __future__ import annotations

from dataclasses import replace
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QContextMenuEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QInputDialog, QMenu, QMessageBox
import pytest

from tests.entry_mutations import update_entry
from tests.ui.fixtures.current_editing import CurrentEditingProject
from transbridge.application.contracts import OperationResult
from transbridge.application.io.identity import EntryKey, SourceNamespace
from transbridge.converter.translation_entry import (
    STAGE_CHECKED,
    STAGE_LABELS,
    STAGE_TRANSLATED,
    STAGE_UNTRANSLATED,
    TranslationEntry,
)
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.ui import context as context_module
from transbridge.ui.workbench.filters_presenter import FilterState
from transbridge.ui.workbench.step2 import Step2PreviewWidget
from transbridge.ui.workbench.translation_table_columns import COL_CHECK, COL_CONTEXT, COL_KEY, COL_TRANSLATION

_APP = QApplication.instance() or QApplication([])


@pytest.fixture
def preview(monkeypatch):
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: SimpleNamespace(token=""))
    collection = TranslationEntryCollection(
        TranslationEntry(
            str(index), f"key-{index}", f"Original {index}", f"译文 {index}", STAGE_TRANSLATED, "NPC_:FULL"
        )
        for index in range(3)
    )
    project = CurrentEditingProject(collection, key="source")
    context = project.context
    widget = Step2PreviewWidget(context)
    widget._editing_project = project
    widget.refresh(context.collection)
    confirmations = []

    def confirm(_parent, title, message, buttons, default):
        confirmations.append(message)
        assert title == "取消翻译"
        assert "清空译文" in message and "未翻译" in message
        assert default == QMessageBox.StandardButton.No
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm)
    yield widget, tuple(collection), confirmations
    widget.close()
    widget.deleteLater()
    project.close()
    _APP.processEvents()


def _cancel_action(widget, row):
    menu = widget._build_context_menu(row)
    return next(action for action in menu.actions() if action.text() == "取消翻译")


def _submenu(widget, row, label):
    menu = widget._build_context_menu(row)
    return next(action.menu() for action in menu.actions() if action.text() == label)


def _stage_action(widget, row, label):
    return next(action for action in _submenu(widget, row, "翻译状态").actions() if action.text() == label)


def _label_action(widget, row, label):
    return next(action for action in _submenu(widget, row, "标签").actions() if action.text() == label)


def test_cancel_translation_is_a_direct_action_and_resets_only_clicked_entry(preview, monkeypatch):
    widget, entries, confirmations = preview
    before = [entry.to_dict() for entry in entries]

    action = _cancel_action(widget, 1)
    assert action.isEnabled()
    action.trigger()

    assert [entry.to_dict() for entry in entries] == before
    entries = tuple(widget._ctx.collection)
    assert entries[1].translation == ""
    assert entries[1].stage == STAGE_UNTRANSLATED
    assert entries[1].original == before[1]["original"]
    assert entries[0].to_dict() == before[0]
    assert entries[2].to_dict() == before[2]
    assert widget._table.model().index(1, COL_TRANSLATION).data(Qt.ItemDataRole.DisplayRole) == "（无译文）"
    assert "未翻译" in widget._table.model().index(1, COL_CONTEXT).data(Qt.ItemDataRole.ToolTipRole)
    assert widget._summary.untranslated == 1
    assert "1 条" in confirmations[0]
    assert widget._ctx.dirty
    stored = {entry.entry_key: entry for entry in widget._editing_project.aggregate.snapshot().entries}
    assert stored[entries[1].identity].translation == ""


@pytest.mark.parametrize("clicked_selected", [False, True])
def test_cancel_translation_uses_selected_ids_after_sorting(preview, clicked_selected):
    widget, entries, confirmations = preview
    table = widget._table
    table.model().setData(table.model().index(0, COL_CHECK), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    table.model().setData(table.model().index(2, COL_CHECK), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    table.horizontalHeader().sectionClicked.emit(COL_KEY)
    table.horizontalHeader().sectionClicked.emit(COL_KEY)
    assert table.model().index(0, COL_KEY).data(Qt.ItemDataRole.UserRole) is entries[2]

    _cancel_action(widget, 0 if clicked_selected else 1).trigger()

    affected = {0, 2} if clicked_selected else {1}
    for index, entry in enumerate(widget._ctx.collection):
        assert entry.translation == ("" if index in affected else f"译文 {index}")
        assert entry.stage == (STAGE_UNTRANSLATED if index in affected else STAGE_TRANSLATED)
    assert f"{len(affected)} 条" in confirmations[0]


@pytest.mark.parametrize("clicked_selected", [False, True])
def test_stage_change_uses_selected_ids_and_preserves_translations(preview, clicked_selected):
    widget, entries, _ = preview
    table = widget._table
    table.model().setData(table.model().index(0, COL_CHECK), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    table.model().setData(table.model().index(2, COL_CHECK), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    generation = widget._table.render_session.generation

    _stage_action(widget, 0 if clicked_selected else 1, "已检查").trigger()

    affected = {0, 2} if clicked_selected else {1}
    for index, entry in enumerate(widget._ctx.collection):
        assert entry.translation == f"译文 {index}"
        assert entry.stage == (STAGE_CHECKED if index in affected else STAGE_TRANSLATED)
        assert entry.revision.value == int(index in affected)
        assert entry is table.entry_at_row(index)
    assert widget.selected_row_entry_keys() == (entries[0].identity, entries[2].identity)
    assert widget._table.render_session.generation == generation


def test_mixed_stage_selection_can_apply_the_clicked_rows_existing_stage(preview):
    widget, entries, _ = preview
    widget._editing_project.install((replace(entries[0], stage=STAGE_CHECKED), *entries[1:]))
    widget._table.model().setData(
        widget._table.model().index(0, COL_CHECK), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole
    )
    widget._table.model().setData(
        widget._table.model().index(1, COL_CHECK), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole
    )

    action = _stage_action(widget, 0, "已检查")
    assert not action.isChecked()
    action.trigger()

    entries = tuple(widget._ctx.collection)
    assert entries[0].stage == entries[1].stage == STAGE_CHECKED
    assert entries[0].revision.value == 0 and entries[1].revision.value == 1
    assert entries[2].stage == STAGE_TRANSLATED


def test_label_toggle_applies_to_the_selected_scope(preview):
    widget, entries, _ = preview
    widget._editing_project.install(entries, label_library={"review": {"name": "待复核", "color": "#123456"}})
    widget._table.selectAll()

    action = _label_action(widget, 0, "● 待复核")
    assert not action.isChecked()
    action.trigger()

    assignments, _ = widget.collect_labels()
    assert all(assignments[entry.id] == {"review"} for entry in entries)
    remove_action = _label_action(widget, 0, "● 待复核")
    assert remove_action.isChecked()
    remove_action.trigger()
    assignments, _ = widget.collect_labels()
    assert all(not assignments[entry.id] for entry in entries)


def test_quick_created_label_is_assigned_to_the_selected_scope(preview, monkeypatch):
    widget, entries, _ = preview
    widget._table.selectAll()
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args: ("新标签", True))

    _label_action(widget, 0, "+ 新建标签…").trigger()

    assignments, library = widget.collect_labels()
    assert len(library) == 1
    label_id = next(iter(library))
    assert library[label_id]["name"] == "新标签"
    assert all(assignments[entry.id] == {label_id} for entry in entries)


def test_label_manager_cannot_apply_changes_to_source_opened_during_dialog(preview, monkeypatch):
    widget, entries, _ = preview
    project = widget._editing_project
    project.install(entries, label_library={"keep": {"name": "Keep", "color": "#123456"}})

    def switch_source(_dialog):
        project.install(entries, key="second.esp", label_library={"new": {"name": "New", "color": "#abcdef"}})
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr("transbridge.ui.workbench.preview_labels.LabelManagerDialog.exec", switch_source)
    _label_action(widget, 0, "管理标签…").trigger()
    assert set(dict(project.aggregate.snapshot().label_library)) == {"new"}
    assert set(widget.collect_labels()[1]) == {"new"}


def test_stage_batch_refreshes_filter_membership_and_statistics(preview):
    widget, entries, _ = preview
    widget._filters_view.apply_state(FilterState(stages=frozenset({STAGE_TRANSLATED})))
    widget._on_filters_changed()
    widget._table.selectAll()

    _stage_action(widget, 0, "已检查").trigger()

    assert all(entry.stage == STAGE_CHECKED for entry in widget._ctx.collection)
    assert widget.filtered_entries() == ()
    assert widget._table.rowCount() == 0
    assert widget._summary.completed == 3


def test_declining_cancel_translation_keeps_everything_unchanged(preview, monkeypatch):
    widget, entries, _ = preview
    widget._table.selectAll()
    before = [entry.to_dict() for entry in entries]
    generation = widget._table.render_session.generation
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)

    _cancel_action(widget, 0).trigger()

    assert [entry.to_dict() for entry in entries] == before
    assert widget._table.render_session.generation == generation


def test_right_click_on_selected_row_keeps_multi_selection(preview, monkeypatch):
    widget, entries, confirmations = preview
    widget.resize(1_200, 800)
    widget.show()
    _APP.processEvents()
    table = widget._table
    table.model().setData(table.model().index(0, COL_CHECK), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    table.model().setData(table.model().index(2, COL_CHECK), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    opened = []

    def execute(menu, _position):
        opened.append([action.text() for action in menu.actions()])
        next(action for action in menu.actions() if action.text() == "取消翻译").trigger()

    monkeypatch.setattr(QMenu, "exec", execute)
    position = table.visualRect(table.model().index(2, COL_KEY)).center()
    QTest.mouseClick(table.viewport(), Qt.MouseButton.RightButton, pos=position)
    # QTest does not synthesize the platform context-menu event on offscreen Qt.
    _APP.sendEvent(
        table.viewport(),
        QContextMenuEvent(QContextMenuEvent.Reason.Mouse, position, table.viewport().mapToGlobal(position)),
    )

    assert opened == [["标签", "翻译状态", "", "查询词典…", "", "取消翻译"]]
    assert "2 条" in confirmations[0]
    entries = tuple(widget._ctx.collection)
    assert entries[0].translation == entries[2].translation == ""
    assert entries[1].translation == "译文 1"


def test_cancel_translation_includes_selected_rows_outside_viewport_after_sort(preview):
    widget, _, confirmations = preview
    collection = TranslationEntryCollection(
        TranslationEntry(str(index), f"key-{index:04d}", "Original", "Translation", STAGE_TRANSLATED, "NPC_:FULL")
        for index in range(600)
    )
    widget._editing_project.install(collection, key="source")
    widget.refresh(widget._ctx.collection)
    for _ in range(5):
        _APP.processEvents()
    table = widget._table
    assert table.rowCount() == 600
    table.selectAll()
    table.horizontalHeader().sectionClicked.emit(COL_KEY)
    assert table.rowCount() == 600

    _cancel_action(widget, 0).trigger()

    assert "600 条" in confirmations[0]
    assert all(entry.translation == "" and entry.stage == STAGE_UNTRANSLATED for entry in widget._ctx.collection)
    assert widget._ctx.variant_revision == 1
    assert widget._summary.untranslated == 600


@pytest.mark.parametrize("filter_kind", ["stage", "translation", "search_all"])
def test_cancel_translation_refreshes_filtered_membership_and_statistics(preview, filter_kind):
    widget, entries, _ = preview
    state = {
        "stage": FilterState(stages=frozenset({STAGE_TRANSLATED})),
        "translation": FilterState(search_translation="译文"),
        "search_all": FilterState(search_all="译文"),
    }[filter_kind]
    widget._filters_view.apply_state(state)
    widget._on_filters_changed()
    widget._table.selectAll()

    _cancel_action(widget, 0).trigger()

    assert all(entry.translation == "" and entry.stage == STAGE_UNTRANSLATED for entry in widget._ctx.collection)
    assert widget._filters_view.state() == state
    assert widget.filtered_entries() == ()
    assert widget._table.rowCount() == 0
    assert widget._summary.untranslated == 3


def test_cancel_translation_disabled_when_scope_is_already_empty_and_untranslated(preview):
    widget, entries, confirmations = preview
    widget._editing_project.install(replace(entry, translation="", stage=STAGE_UNTRANSLATED) for entry in entries)
    widget._table.selectAll()

    action = _cancel_action(widget, 1)
    assert not action.isEnabled()
    action.trigger()
    assert not confirmations


@pytest.mark.parametrize("stage", sorted(STAGE_LABELS))
@pytest.mark.parametrize("translation", ["", "Existing translation"])
def test_cancel_translation_clears_draft_text_and_resets_all_existing_stages(preview, stage, translation):
    widget, entries, _ = preview
    target = replace(entries[0], stage=stage, translation=translation)
    widget._editing_project.install([target])
    action = _cancel_action(widget, 0)

    assert action.isEnabled() == bool(translation or stage != STAGE_UNTRANSLATED)
    action.trigger()

    target = widget._ctx.collection.get(target.identity)
    assert target.translation == ""
    assert target.stage == STAGE_UNTRANSLATED


def test_already_empty_entries_are_not_counted_as_changes(preview):
    widget, entries, confirmations = preview
    widget._editing_project.install((
        entries[0],
        replace(entries[1], translation="", stage=STAGE_UNTRANSLATED),
        entries[2],
    ))
    widget._table.selectAll()

    _cancel_action(widget, 0).trigger()

    assert "2 条" in confirmations[0]
    assert all(entry.translation == "" and entry.stage == STAGE_UNTRANSLATED for entry in widget._ctx.collection)


@pytest.mark.parametrize("change", ["source", "collection", "translation"])
def test_content_changes_during_confirmation_abort_without_overwriting(preview, monkeypatch, change):
    widget, entries, _ = preview
    warnings = []
    before = entries[0].to_dict()

    def confirm(*_args):
        if change == "source":
            widget._ctx._active_key = "another-source"
        elif change == "collection":
            widget._ctx.active_slot.collection = TranslationEntryCollection([replace(entries[0])])
        else:
            update_entry(widget._ctx.collection, entries[0], translation="Newer translation")
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    _cancel_action(widget, 0).trigger()

    current = widget._ctx.collection.get(entries[0].identity) if change != "source" else entries[0]
    assert current.translation == ("Newer translation" if change == "translation" else before["translation"])
    assert current.stage == before["stage"]
    assert widget._editing_project.aggregate.revision == 0
    assert len(warnings) == 1
    assert "重新选择" in warnings[0]


@pytest.fixture
def authority(preview, monkeypatch):
    widget, visible, _ = preview
    context = widget._ctx
    project = widget._editing_project
    other_key = EntryKey(SourceNamespace("source:plugin:other"), visible[0].key)
    other = replace(visible[0], entry_key=other_key, translation="Other source")
    project.install(
        (*visible, other),
        labels={visible[0].identity: ("keep",)},
        label_library={"keep": {"name": "Keep", "color": "#FFFFFF"}},
    )
    context.collection = TranslationEntryCollection(visible)
    aggregate = project.aggregate
    lifecycle = project.harness.service
    commit = lifecycle.commit_active_variant
    before = [entry.to_dict() for entry in visible]
    monkeypatch.setattr(lifecycle, "commits", [], raising=False)

    def record_commit(changes, runtime, *, expected_project_revision):
        assert [entry.to_dict() for entry in visible] == before
        assert expected_project_revision == 0
        result = commit(changes, runtime, expected_project_revision=expected_project_revision)
        if result.is_success:
            lifecycle.commits.append(aggregate.revision)
            # A synchronous projection subscriber can rebuild every Qt item.
            context.label_data_changed.emit()
        return result

    monkeypatch.setattr(lifecycle, "commit_active_variant", record_commit)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    return aggregate, lifecycle, other_key, warnings


def test_authoritative_batch_commits_once_and_keeps_other_sources_and_labels(preview, authority):
    widget, entries, _ = preview
    aggregate, lifecycle, other_key, warnings = authority
    widget._reload_projected_labels()
    labels = widget.collect_labels()
    widget._table.selectAll()

    _cancel_action(widget, 0).trigger()

    assert lifecycle.commits == [1]
    states = {entry.entry_key: entry for entry in aggregate.snapshot().entries}
    assert states[other_key].translation == "Other source"
    assert states[other_key].stage.value == STAGE_TRANSLATED
    assert states[entries[0].identity].labels == ("keep",)
    for row, entry in enumerate(widget._ctx.collection):
        assert entry.translation == states[entry.identity].translation == ""
        assert entry.stage == states[entry.identity].stage.value == STAGE_UNTRANSLATED
        assert entry.revision == states[entry.identity].revision == entries[row].revision.next()
        assert widget._table.model().index(row, COL_TRANSLATION).data(Qt.ItemDataRole.DisplayRole) == "（无译文）"
    assert widget.collect_labels() == labels
    assert not warnings


def test_authoritative_stage_batch_commits_once_and_keeps_translations_and_other_sources(preview, authority):
    widget, entries, _ = preview
    aggregate, lifecycle, other_key, warnings = authority
    widget._table.selectAll()

    _stage_action(widget, 0, "已检查").trigger()

    assert lifecycle.commits == [1]
    states = {entry.entry_key: entry for entry in aggregate.snapshot().entries}
    assert states[other_key].translation == "Other source"
    assert states[other_key].stage.value == STAGE_TRANSLATED
    for row, entry in enumerate(widget._ctx.collection):
        assert entry.translation == states[entry.identity].translation == f"译文 {row}"
        assert entry.stage == states[entry.identity].stage.value == STAGE_CHECKED
        assert entry.revision == states[entry.identity].revision == entries[row].revision.next()
        assert "已检查" in widget._table.model().index(row, COL_CONTEXT).data(Qt.ItemDataRole.ToolTipRole)
    assert not warnings


def test_authoritative_label_batch_commits_once_and_keeps_other_sources(preview, authority):
    widget, entries, _ = preview
    aggregate, lifecycle, other_key, warnings = authority
    widget._reload_projected_labels()
    widget._table.selectAll()

    _label_action(widget, 0, "● Keep").trigger()

    assert lifecycle.commits == [1]
    states = {entry.entry_key: entry for entry in aggregate.snapshot().entries}
    assert states[other_key].labels == ()
    assert all(states[entry.identity].labels == ("keep",) for entry in entries)
    assignments, _ = widget.collect_labels()
    assert all(assignments[entry.id] == {"keep"} for entry in entries)
    assert not warnings


def test_authoritative_stage_batch_failure_is_atomic(preview, authority, monkeypatch):
    widget, entries, _ = preview
    aggregate, lifecycle, _, warnings = authority
    widget._table.selectAll()
    before = [entry.to_dict() for entry in entries]
    stored = aggregate.snapshot()
    monkeypatch.setattr(
        lifecycle,
        "commit_active_variant",
        lambda *_args, **_kwargs: OperationResult.from_exception(ValueError("Unable to save the changes")),
    )

    _stage_action(widget, 0, "已检查").trigger()

    assert [entry.to_dict() for entry in widget._ctx.collection] == before
    assert [entry.to_dict() for entry in widget.filtered_entries()] == before
    assert aggregate.snapshot() == stored
    assert not lifecycle.commits
    assert len(warnings) == 1
    assert "状态未改变" in warnings[0]
    assert "核对词条" in warnings[0] and "刷新" not in warnings[0] and "invalid" not in warnings[0]


@pytest.mark.parametrize(
    "failure", ["stale", "commit", "missing_service", "missing_identity", "opening", "failed_view"]
)
def test_authoritative_failure_keeps_visible_and_stored_translations(preview, authority, monkeypatch, failure):
    widget, entries, _ = preview
    aggregate, lifecycle, _, warnings = authority
    widget._table.selectAll()
    if failure == "missing_service":
        monkeypatch.setattr(widget._ctx, "_project_commands", None)
    elif failure == "missing_identity":
        monkeypatch.setattr(type(widget._ctx), "active_version_identity", property(lambda _context: None))
    elif failure == "stale":
        monkeypatch.setattr(type(widget._ctx), "variant_revision", property(lambda _context: 99))
    elif failure == "opening":
        monkeypatch.setattr(type(widget._ctx), "project_opening", property(lambda _context: True))
    elif failure == "failed_view":
        widget._ctx.project_view_failed = True
    else:
        monkeypatch.setattr(
            lifecycle,
            "commit_active_variant",
            lambda *_args, **_kwargs: OperationResult.from_exception(ValueError("Unable to save the changes")),
        )
    before = [entry.to_dict() for entry in entries]
    stored = aggregate.snapshot()

    _cancel_action(widget, 0).trigger()

    assert [entry.to_dict() for entry in widget._ctx.collection] == before
    assert [entry.to_dict() for entry in widget.filtered_entries()] == before
    assert aggregate.snapshot() == stored
    assert not lifecycle.commits
    assert len(warnings) == 1
    assert "译文未改变" in warnings[0]
    assert "刷新" not in warnings[0] and "invalid" not in warnings[0]
    if failure == "stale":
        assert "重新选择词条" in warnings[0] and "Variant" not in warnings[0]
    elif failure == "commit":
        assert "核对词条" in warnings[0]
    else:
        assert "暂时无法编辑" in warnings[0]
