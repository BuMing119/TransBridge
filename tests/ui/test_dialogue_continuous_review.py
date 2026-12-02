"""Continuous translation/review workflow, adaptive heights, and lazy tab index tests."""

from __future__ import annotations

from dataclasses import replace
from io import BytesIO
from threading import Event
from types import SimpleNamespace

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget
import pytest

from tests.dialogue_catalog_support import dialogue_plugin, field, plugin_bytes, record
from tests.dialogue_support import dialogue_entries, dialogue_entry
from tests.ui import test_dialogue_editor as editor_tests
from tests.ui.fixtures.current_editing import CurrentEditingProject
from tests.ui.responsive_layout_support import apply_layout_font, settle_layout, themed_layout_app as themed_layout_app
from transbridge.application.dialogue import loading
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.converter.translation_entry import (
    STAGE_QUESTIONABLE,
    STAGE_REVIEWED,
    STAGE_TRANSLATED,
    STAGE_UNTRANSLATED,
)
from transbridge.parser.plugin.plugin_with_context import SSEPluginWithContext
from transbridge.ui import context as context_module
from transbridge.ui.dialogue.controller import DialogueEditorController
from transbridge.ui.dialogue.models import STAGE_ROLE
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.theme_service import ThemePreference, ThemeService
from transbridge.ui.workbench.step2 import Step2PreviewWidget
from transbridge.ui.workbench.translation_table_columns import COL_ORIGINAL

editor = editor_tests.editor


def _mixed_entries():
    base = list(dialogue_entries())
    race_single = replace(
        dialogue_entry("RACE", "00000030", quest=None, parent=None, order=6),
        stage=STAGE_UNTRANSLATED,
    )
    mgef_1 = replace(
        dialogue_entry("MGEF", "00000031", quest=None, parent=None, order=7, index=1),
        translation="已有译文",
        stage=STAGE_TRANSLATED,
    )
    mgef_2 = replace(
        dialogue_entry("MGEF", "00000032", quest=None, parent=None, order=8, index=1),
        translation="",
        stage=STAGE_UNTRANSLATED,
    )
    return tuple(base + [race_single, mgef_1, mgef_2])


def test_state_aware_confirm_promotes_untranslated_then_reviewed_without_sync_prompt(editor, monkeypatch):
    entries = _mixed_entries()
    editor._editing_project.install(entries, esp_path="fixture.esp")
    editor_tests.drain(editor)

    sync_calls = []
    monkeypatch.setattr(
        "transbridge.ui.dialogue.controller.synchronize_translation",
        lambda *a, **kw: sync_calls.append(a) or None,
    )

    untranslated = entries[2]
    translated = entries[-2]

    editor.open_entry(untranslated.identity)
    view = editor.view
    assert view.stage_badge.text() == "未翻译"
    assert view.apply_next_button.property("tbSemanticState") == "primary"
    assert view.apply_next_button.text() == "应用并下一条"
    assert view.copy_key_button.isEnabled()

    view.translation.setPlainText("新对话译文")
    view.apply_next_button.click()
    assert editor.context.collection.get(untranslated.identity).translation == "新对话译文"
    assert editor.context.collection.get(untranslated.identity).stage == STAGE_TRANSLATED
    assert len(sync_calls) == 1
    assert editor._current.before.entry_key == entries[3].identity

    editor.open_entry(translated.identity)
    assert view.stage_badge.text() == "已翻译"
    assert view.apply_next_button.property("tbSemanticState") == "success"
    assert view.apply_next_button.property("tbStageAction") == "true"
    assert view.apply_next_button.text() == "审核并下一条"
    assert view.confirm_menu_button.property("tbSemanticState") == "success"

    # Proofreading unchanged text must promote STAGE_TRANSLATED -> STAGE_REVIEWED without triggering sync.
    view.apply_next_button.click()
    assert editor.context.collection.get(translated.identity).stage == STAGE_REVIEWED
    assert len(sync_calls) == 1
    assert editor._current.before.entry_key == entries[-1].identity


def test_auto_advance_toggle_controls_staying_on_entry_and_button_labels(editor):
    entries = _mixed_entries()
    editor._editing_project.install(entries, esp_path="fixture.esp")
    editor_tests.drain(editor)

    target = entries[-2]  # STAGE_TRANSLATED
    editor.open_entry(target.identity)
    view = editor.view
    view.auto_advance_checkbox.setChecked(False)
    assert view.apply_next_button.text() == "审核通过"

    view.apply_next_button.click()
    assert editor.dialog.isVisible()
    assert editor._current.before.entry_key == target.identity
    assert editor.context.collection.get(target.identity).stage == STAGE_REVIEWED
    assert view.apply_next_button.text() == "保存译文"


def test_shortcuts_stage_actions_navigation_copy_and_empty_guard(editor):
    entries = _mixed_entries()
    editor._editing_project.install(entries, esp_path="fixture.esp")
    editor_tests.drain(editor)

    first = entries[-3]  # RACE untranslated
    second = entries[-2]  # MGEF translated
    third = entries[-1]  # MGEF untranslated

    editor.open_entry(first.identity)
    editor_tests.drain(editor)
    view = editor.view

    # F1 must refuse blank translation cleanly without overwriting stage.
    QTest.keyClick(view.translation, Qt.Key.Key_F1)
    assert "译文为空" in view.message.text()
    assert editor.context.collection.get(first.identity).stage == STAGE_UNTRANSLATED

    # Ctrl+Shift+C copies original into translation box and updates char count.
    QTest.keyClick(
        view.translation,
        Qt.Key.Key_C,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    assert view.translation.toPlainText() == first.original
    assert f"{len(first.original)} → {len(first.original)} 字" == view.char_count_label.text()

    # F3 marks questionable and advances along the opening list.
    QTest.keyClick(view.translation, Qt.Key.Key_F3)
    editor_tests.drain(editor)
    assert editor.context.collection.get(first.identity).stage == STAGE_QUESTIONABLE
    assert editor._current.before.entry_key == second.identity

    # Alt+Down / Alt+Up move without changing stage.
    QTest.keyClick(view.translation, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    editor_tests.drain(editor)
    assert editor._current.before.entry_key == third.identity
    QTest.keyClick(view.translation, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
    editor_tests.drain(editor)
    assert editor._current.before.entry_key == second.identity
    assert editor.context.collection.get(second.identity).stage == STAGE_TRANSLATED

    # F2 reviews current entry and advances to third.
    QTest.keyClick(view.translation, Qt.Key.Key_F2)
    editor_tests.drain(editor)
    assert editor.context.collection.get(second.identity).stage == STAGE_REVIEWED
    assert editor._current.before.entry_key == third.identity

    # Save-only menu action saves text without changing stage or advancing.
    view.translation.setPlainText("草稿暂存")
    save_only = view.confirm_menu_button.menu().actions()[-1]
    save_only.trigger()
    assert editor._current.before.entry_key == third.identity
    assert editor.context.collection.get(third.identity).translation == "草稿暂存"
    assert editor.context.collection.get(third.identity).stage == STAGE_UNTRANSLATED


@pytest.mark.parametrize("via_shortcut", [False, True], ids=["main-button", "f1"])
@pytest.mark.parametrize(
    ("saved_text", "draft_text"), [("", ""), ("待确认译文", " \t\n ")], ids=["empty", "whitespace"]
)
def test_translated_confirmation_rejects_blank_draft_without_a_write(editor, via_shortcut, saved_text, draft_text):
    first, second = _mixed_entries()[-2:]
    first = replace(first, translation=saved_text, stage=STAGE_UNTRANSLATED)
    project = editor._editing_project
    project.install((first, second), esp_path="fixture.esp")
    editor.open_entry(first.identity)
    editor_tests.drain(editor)
    view = editor.view
    before = project.aggregate.snapshot()
    navigation = view.navigation_label.text()
    view.translation.setPlainText(draft_text)

    if via_shortcut:
        QTest.keyClick(view.translation, Qt.Key.Key_F1)
    else:
        QTest.mouseClick(view.apply_next_button, Qt.MouseButton.LeftButton)

    assert "译文为空" in view.message.text()
    assert view.translation.hasFocus()
    assert editor.dialog.isVisible()
    assert view.navigation_label.text() == navigation
    assert editor._current.before.entry_key == first.identity
    assert view.translation.toPlainText() == draft_text
    assert editor._current.changed == (draft_text != saved_text)
    assert project.aggregate.snapshot() == before
    stored = editor.context.collection.get(first.identity)
    assert (stored.translation, stored.stage) == (saved_text, STAGE_UNTRANSLATED)

    valid_text = "  合格译文\n "
    view.translation.setPlainText(valid_text)
    if via_shortcut:
        QTest.keyClick(view.translation, Qt.Key.Key_F1)
    else:
        QTest.mouseClick(view.apply_next_button, Qt.MouseButton.LeftButton)

    state = next(state for state in project.aggregate.snapshot().entries if state.entry_key == first.identity)
    assert (state.translation, state.stage.value) == (valid_text, STAGE_TRANSLATED)
    assert editor._current.before.entry_key == second.identity


def test_plain_apply_preserves_whitespace_without_auto_promoting(editor):
    target = _mixed_entries()[-1]
    project = editor._editing_project
    project.install((target,), esp_path="fixture.esp")
    editor.open_entry(target.identity)
    editor.view.translation.setPlainText(" \t\n ")
    QTest.mouseClick(editor.view.apply_button, Qt.MouseButton.LeftButton)

    (state,) = project.aggregate.snapshot().entries
    assert (state.translation, state.stage.value) == (" \t\n ", STAGE_UNTRANSLATED)
    assert not editor.dialog.isVisible()


def test_ordinary_only_review_recovers_record_navigation_after_empty_dialogue_index(editor, monkeypatch):
    first = replace(
        dialogue_entry("RACE", "00000030", quest=None, parent=None, order=0),
        translation="初译",
        stage=STAGE_TRANSLATED,
    )
    second = dialogue_entry("RACE", "00000031", quest=None, parent=None, order=1, index=2)
    source = plugin_bytes({
        "RACE": record("RACE", 0x30, field("FULL", b"First race\0"))
        + record("RACE", 0x31, field("FULL", b"Second race\0")),
    })
    plugin = SSEPluginWithContext.from_stream(BytesIO(source), "fixture.esp")
    editor._editing_project.install((first, second), esp_path="fixture.esp", plugin=plugin)
    editor_tests.drain(editor)

    started, release = Event(), Event()
    read_catalog = loading.read_dialogue_catalog

    def wait_for_catalog(plugin):
        started.set()
        assert release.wait(5)
        return read_catalog(plugin)

    monkeypatch.setattr(loading, "read_dialogue_catalog", wait_for_catalog)
    table = editor.preview._table
    assert table.activate_entry_editor(table.model().index(0, COL_ORIGINAL))
    view = editor.view
    assert view.browsing_mode == "record"
    assert not started.is_set()
    try:
        view.browse_tabs.setCurrentIndex(1)
        assert started.wait(3)
        QApplication.processEvents()
        assert view.browsing_mode == "dialogue"
        assert "补全" in view.context_reason.text()
        assert view.navigation_label.text() == "打开时列表 · 1 / 2"
        view.translation.setPlainText("第一条审核稿")
        view.next_button.click()
        assert view.original.toPlainText() == second.original
        assert view.translation.toPlainText() == second.translation
        view.previous_button.click()
        assert view.translation.toPlainText() == "第一条审核稿"
    finally:
        release.set()
        editor_tests.drain(editor)

    assert view.browsing_mode == "record"
    assert not view.browse_tabs.isTabVisible(1)
    assert view.record_model.entries[0].identity == first.identity
    assert view.translation.toPlainText() == "第一条审核稿"
    assert view.apply_next_button.text() == "审核并下一条"
    view.apply_next_button.click()
    editor_tests.drain(editor)
    assert view.record_model.entries[0].identity == second.identity
    assert view.original.toPlainText() == second.original
    assert view.translation.toPlainText() == second.translation
    assert view.navigation_label.text() == "打开时列表 · 2 / 2"
    reviewed = editor.context.collection.get(first.identity)
    assert (reviewed.translation, reviewed.stage) == ("第一条审核稿", STAGE_REVIEWED)

    view.translation.setPlainText("第二条未提交草稿")
    view.previous_button.click()
    assert view.record_model.entries[0].identity == first.identity
    assert view.translation.toPlainText() == "第一条审核稿"
    assert view.navigation_label.text() == "打开时列表 · 1 / 2"
    view.translation.setPlainText("第一条再次编辑")
    view.confirm_menu_button.menu().actions()[-1].trigger()
    assert editor.context.collection.get(first.identity).translation == "第一条再次编辑"
    view.next_button.click()
    assert view.translation.toPlainText() == "第二条未提交草稿"
    assert editor.context.collection.get(second.identity).translation == second.translation


def test_ordinary_record_ignores_dialogue_index_for_removed_entry(editor, monkeypatch):
    ordinary = dialogue_entry("RACE", "00000030", quest=None, parent=None, order=0)
    task = dialogue_entries()[2]
    editor._editing_project.install((ordinary, task), esp_path="fixture.esp")
    started, release = Event(), Event()
    build = editor._loader.build

    def wait_on_first_build(*args, **kwargs):
        if not started.is_set():
            started.set()
            assert release.wait(5)
        return build(*args, **kwargs)

    monkeypatch.setattr(editor._loader, "build", wait_on_first_build)
    editor.open_entry(ordinary.identity)
    view = editor.view
    try:
        view.browse_tabs.setCurrentIndex(1)
        assert started.wait(3)
        view.translation.setPlainText("仍在编辑普通记录")
        collection = editor.context.collection
        collection.remove(task.identity)
        editor.context.collection_changed.emit(collection)
    finally:
        release.set()
        editor_tests.drain(editor)

    assert view.browsing_mode == "record"
    assert view.record_model.entries[0].identity == ordinary.identity
    assert view.translation.toPlainText() == "仍在编辑普通记录"
    assert view.navigation_label.text() == "打开时列表 · 1 / 1"


def test_ordinary_plugin_record_keeps_dialogue_tab_visible_and_lazy_loads_on_click(monkeypatch):
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: SimpleNamespace(token=""))
    entries = _mixed_entries()
    project = CurrentEditingProject(entries, esp_path="fixture.esp")
    context = project.context
    context.active_slot.plugin = dialogue_plugin()
    parent = QWidget()
    preview = Step2PreviewWidget(context, parent)
    preview.refresh(context.collection)
    controller = DialogueEditorController(context, parent, preview, [], projection=project.store)
    builds = []
    original_build = controller._loader.build
    monkeypatch.setattr(controller._loader, "build", lambda *a, **kw: builds.append(True) or original_build(*a, **kw))

    try:
        mgef_entry = entries[-2]
        controller.open_entry(mgef_entry.identity)
        editor_tests.drain(controller)

        # No quest index built on ordinary record open, yet 话题与对话 tab remains visible.
        assert builds == []
        assert controller.view.browsing_mode == "record"
        assert controller.view.browse_tabs.isTabVisible(0)
        assert controller.view.browse_tabs.isTabVisible(1)
        assert controller.view.context_splitter.isHidden()
        assert not controller.view.context_panel.isEnabled()

        # Record table keeps 3 columns matching the Workbench and preserves stage metadata in role/tooltip.
        assert controller.view.record_model.columnCount() == 3
        assert [controller.view.record_model.headerData(col, Qt.Orientation.Horizontal) for col in range(3)] == [
            "字段",
            "原文",
            "译文",
        ]
        assert controller.view.record_model.index(0, 0).data(STAGE_ROLE) == STAGE_TRANSLATED
        assert "已翻译" in controller.view.record_model.index(0, 0).data(Qt.ItemDataRole.ToolTipRole)

        # Single-field ESP record keeps compact upper height so translation panel gets most space.
        sizes = controller.view.vertical_splitter.sizes()
        assert sizes[0] <= 220

        # Clicking 话题与对话 tab builds the quest index on demand and opens quest context.
        controller.view.browse_tabs.setCurrentIndex(1)
        editor_tests.drain(controller)
        assert len(builds) == 1
        assert controller.view.browsing_mode == "dialogue"
        assert controller.view.context_panel.isEnabled()
        assert controller.view.table_model.rowCount() > 0
    finally:
        editor_tests.drain(controller)
        controller.close()
        preview.close()
        parent.close()
        parent.deleteLater()
        project.close()


@pytest.mark.parametrize("mode", [ThemeMode.LIGHT, ThemeMode.DARK])
def test_compact_editor_fits_820_at_14pt_with_split_menu_and_auto_advance(layout_app, editor, mode):
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=mode, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(layout_app, create_builtin_registry(), preferences)
    service.start()
    try:
        editor.open_entry(dialogue_entries()[2].identity)
        view = editor.view
        service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False)
        apply_layout_font(editor.dialog, service.snapshot(), 14)
        editor.dialog.resize(820, 580)
        settle_layout(layout_app)

        assert view.auto_advance_checkbox.isVisible()
        assert view.confirm_menu_button.isVisible()
        for widget in (
            view.draft_label,
            view.auto_advance_checkbox,
            view.navigation_label,
            view.previous_button,
            view.next_button,
            view.discard_button,
            view.apply_button,
            view.apply_next_button,
            view.confirm_menu_button,
        ):
            assert view.editor_panel.rect().contains(widget.geometry())
        assert view.draft_label.geometry().bottom() < view.apply_next_button.geometry().top()
    finally:
        service.close()
