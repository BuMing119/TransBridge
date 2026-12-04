"""IME composition and long navigation counts must not overlap editor hints."""

from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtGui import QInputMethodEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QDialog, QPlainTextEdit
import pytest

from tests.dialogue_support import dialogue_entries
from tests.ui import test_dialogue_editor as editor_tests
from tests.ui.responsive_layout_support import apply_layout_font, settle_layout, themed_layout_app as themed_layout_app
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.ui.dialogue.view import DialogueEditorView
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.theme_service import ThemePreference, ThemeService

editor = editor_tests.editor


def test_record_switches_preserve_default_and_dragged_splitter_geometry(own_window):
    app = editor_tests._APP
    view = own_window(DialogueEditorView())
    entries = dialogue_entries()
    view.resize(1100, 730)
    view.body.setEnabled(True)
    view.set_record_available(True)
    view.set_browse_mode("record")
    view.show_record(entries[:1], 0)
    view.show()
    settle_layout(app)

    def geometry():
        settle_layout(app)
        return view.vertical_splitter.sizes(), QRect(view.translation.mapTo(view, QPoint()), view.translation.size())

    before = geometry()
    assert 195 <= before[0][0] <= 230
    assert before[0][1] > before[0][0]
    for count in (5, 1):
        view.set_browse_mode("record")
        view.show_record(entries[:count], 0)
        assert view.record_model.rowCount() == count
        assert geometry() == before

    handle = view.vertical_splitter.handle(1)
    center = handle.rect().center()
    QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=center)
    QTest.mouseMove(handle, center + QPoint(0, 60))
    QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=center)
    custom = geometry()
    assert custom != before
    for count in (5, 1):
        view.set_browse_mode("record")
        view.show_record(entries[:count], 0)
        assert geometry() == custom
    view.set_browse_mode("dialogue")
    view.set_browse_mode("record")
    assert geometry() == custom
    view.close()


def test_dialogue_feedback_keeps_geometry_and_exposes_full_diagnostic(editor):
    app = editor_tests._APP
    editor.open_entry(dialogue_entries()[2].identity)
    view = editor.view
    assert view.browsing_mode == "dialogue"

    def geometry():
        settle_layout(app)
        return tuple(QRect(control.mapTo(view, QPoint()), control.size()) for control in (view.table, view.translation))

    view.show_message("")
    idle = geometry()
    editor.select_topic(editor._topic, editor._row)
    assert "条关联词条" in view.message.full_text
    assert geometry() == idle
    error = "保存失败：\n" + "请核对工程版本和当前译文。" * 100
    view.show_message(error, error=True)
    assert geometry() == idle
    assert "\n" not in view.message.text() and len(view.message.text()) < len(error)
    assert view.message.toolTip() == error
    editor._redisplay()
    assert view.message.toolTip() == error
    assert geometry() == idle

    button = view._status.details_button
    button.setFocus()
    assert button.hasFocus()
    QTest.keyClick(button, Qt.Key.Key_Space)
    settle_layout(app)
    detail = view._status.findChild(QDialog)
    assert detail.isVisible()
    text = detail.findChild(QPlainTextEdit)
    assert text.isReadOnly() and error in text.toPlainText()
    detail.reject()
    view.show_message("", error=True)
    assert geometry() == idle


def test_empty_translation_composition_has_no_overlapping_hint_and_commits_normally(editor):
    editor.open_entry(dialogue_entries()[2].identity)
    field = editor.view.translation
    assert field.toPlainText() == ""
    editor_tests._APP.sendEvent(field, QInputMethodEvent("han's", []))
    assert field.textCursor().block().layout().preeditAreaText() == "han's"
    assert field.placeholderText() == ""
    assert field.toPlainText() == ""
    commit = QInputMethodEvent()
    commit.setCommitString("寒霜")
    editor_tests._APP.sendEvent(field, commit)
    assert field.toPlainText() == "寒霜"
    assert editor._current.text == "寒霜"
    field.undo()
    assert field.toPlainText() == ""


def test_cancelled_composition_keeps_empty_translation_without_a_draft(editor):
    editor.open_entry(dialogue_entries()[2].identity)
    field = editor.view.translation
    editor_tests._APP.sendEvent(field, QInputMethodEvent("han", []))
    editor_tests._APP.sendEvent(field, QInputMethodEvent())
    assert field.toPlainText() == ""
    assert not editor._drafts
    assert field.placeholderText() == ""


def test_editor_fields_keep_visible_labels_for_populated_and_empty_text(editor):
    editor.open_entry(dialogue_entries()[2].identity)
    view = editor.view
    editor_tests._APP.processEvents()
    for label, field in ((view.original_label, view.original), (view.translation_label, view.translation)):
        assert label.isVisible()
        assert label.buddy() is field
        assert label.geometry().bottom() < field.geometry().top()
    assert view.translation.placeholderText() == ""
    assert view.apply_button.text() == "应用并返回"
    assert view.apply_next_button.property("tbSemanticState") == "primary"


def test_four_digit_navigation_total_remains_on_one_line_at_minimum_window_size(editor):
    editor.open_entry(dialogue_entries()[2].identity)
    editor.dialog.resize(820, 580)
    editor.view.show_navigation(1, 8291, False)
    editor_tests._APP.processEvents()
    label = editor.view.navigation_label
    assert label.text() == "打开时列表 · 2 / 8291"
    assert not label.wordWrap()
    assert label.width() >= label.sizeHint().width()
    assert label.geometry().bottom() < editor.view.discard_button.geometry().top()


@pytest.mark.parametrize("point_size", [10, 14])
def test_narrow_editor_keeps_draft_status_and_actions_readable(layout_app, editor, point_size):
    from types import SimpleNamespace

    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(layout_app, create_builtin_registry(), preferences)
    service.start()
    target = dialogue_entries()[2].identity
    editor.open_entry(target)
    view = editor.view
    view.translation.setPlainText("本轮正在编辑的完整译文")
    view.show_navigation(1, 8291, False)
    try:
        for mode in (ThemeMode.LIGHT, ThemeMode.DARK):
            service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False)
            apply_layout_font(editor.dialog, service.snapshot(), point_size)
            editor.dialog.resize(820, 580)
            settle_layout(layout_app)
            assert view.translation.font().pointSizeF() == point_size
            assert editor.dialog.width() == 820
            assert view.draft_label.text() == "未应用草稿 1 条"
            assert view.draft_label.width() >= view.draft_label.sizeHint().width()
            assert view.navigation_label.width() >= view.navigation_label.sizeHint().width()
            assert view.translation.height() >= 60
            for button in (view.previous_button, view.next_button, view.discard_button, view.apply_next_button):
                assert view.draft_label.geometry().bottom() < button.geometry().top()
                assert view.editor_panel.rect().contains(button.geometry())
            assert view.translation.toPlainText() == "本轮正在编辑的完整译文"
        view.apply_next_button.click()
        assert editor.context.collection.get(target).translation == "本轮正在编辑的完整译文"
    finally:
        editor.discard()
        service.close()
