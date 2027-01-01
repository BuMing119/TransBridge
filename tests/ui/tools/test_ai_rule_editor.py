from __future__ import annotations

from types import SimpleNamespace

from PyQt6.QtCore import QItemSelectionModel, Qt
from PyQt6.QtGui import QPalette
from PyQt6.QtTest import QSignalSpy, QTest
from PyQt6.QtWidgets import QApplication, QComboBox, QWidget

from tests.ui.responsive_layout_support import apply_layout_font, settle_layout, themed_layout_app as themed_layout_app
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.paratranz.config_manager import ActionRule, apply_rules
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.theme_service import ThemeApplyStatus, ThemePreference, ThemeService
from transbridge.ui.tools.ai_translator._rule_editor_widget import (
    _CheckableFilterButton,
    _RuleEditorWidget,
)
from transbridge.ui.tools.ai_translator.config_view import AITranslatorView, ConfigAutosaveBinding

_APP = QApplication.instance() or QApplication([])


def _app() -> QApplication:
    return _APP


def _set_checked(button: _CheckableFilterButton, label: str) -> None:
    action = next(action for action in button._actions if action.text() == label)
    action.setChecked(True)


def test_reloading_identical_rules_reuses_editors_but_changed_rules_are_rendered(own_window):
    editor = own_window(_RuleEditorWidget())
    table = editor._table
    table.selectRow(0)
    controls = [table.cellWidget(0, column) for column in (1, 2, 3)]
    changes = QSignalSpy(editor.rules_changed)
    rules = editor.get_rules()

    editor.set_rules([rule.to_dict() for rule in reversed(rules)])
    assert [table.cellWidget(0, column) for column in (1, 2, 3)] == controls
    assert table.selectionModel().selectedRows()[0].row() == 0
    assert editor.get_rules() == rules

    editor.set_rules([ActionRule("different", 0, action="skip")])
    assert table.rowCount() == 1
    assert table.cellWidget(0, 3).currentData() == "skip"
    assert editor.get_rules()[0].rule_id == "different"
    assert not len(changes)


def test_rule_editor_uses_constrained_controls_and_projects_multi_selects() -> None:
    _app()
    editor = _RuleEditorWidget()
    changes: list[None] = []
    editor.rules_changed.connect(lambda: changes.append(None))

    editor._on_add()
    row = editor._table.rowCount() - 1
    priority = editor._table.item(row, 0)
    stage = editor._table.cellWidget(row, 1)
    category = editor._table.cellWidget(row, 2)
    action = editor._table.cellWidget(row, 3)

    assert not priority.flags() & Qt.ItemFlag.ItemIsEditable
    assert isinstance(stage, _CheckableFilterButton)
    assert isinstance(category, _CheckableFilterButton)
    assert isinstance(action, QComboBox)

    _set_checked(stage, "未翻译")
    _set_checked(stage, "有疑问")
    _set_checked(category, "对话")
    action.setCurrentIndex(action.findData("translate"))

    rule = editor.get_rules()[row]
    assert rule.status_filter == {0, 2}
    assert rule.category_filter == {"对话"}
    assert rule.action == "translate"
    assert len(changes) >= 5
    editor.close()


def test_rule_move_reindexes_priorities_and_changes_runtime_order() -> None:
    _app()
    editor = _RuleEditorWidget()
    editor.set_rules([
        ActionRule("first", 0, {0}, action="skip"),
        ActionRule("second", 1, {0}, action="translate"),
    ])
    editor._table.selectRow(1)

    editor._on_move_up()

    rules = editor.get_rules()
    assert [(rule.rule_id, rule.priority) for rule in rules] == [("second", 0), ("first", 1)]
    entry = TranslationEntry("entry", "key", "source", "", 0, "INFO:NAM1|quest")
    assert apply_rules(rules, [entry])[entry.id] == "translate"
    editor.close()


def test_cleared_rule_selection_cannot_reorder_or_delete_a_rule() -> None:
    editor = _RuleEditorWidget()
    editor.set_rules([ActionRule("first", 0), ActionRule("second", 1)])
    changes = QSignalSpy(editor.rules_changed)

    for current in (-1, 0, 1):
        if current >= 0:
            editor._table.selectRow(current)
            editor._table.clearSelection()
        assert editor._table.currentRow() == current
        assert editor._selection_bar.isHidden()
        for button in (editor._btn_up, editor._btn_down, editor._btn_delete):
            assert not button.isEnabled()
            button.click()
        editor._on_move_down()
        editor._on_move_up()
        editor._on_delete()
        assert [rule.rule_id for rule in editor.get_rules()] == ["first", "second"]
    assert len(changes) == 0
    editor.close()


def test_rule_editors_and_keyboard_actions_keep_the_selected_priority_and_button_roles():
    editor = _RuleEditorWidget()
    editor.set_rules([ActionRule("a", 0), ActionRule("b", 1)])
    editor.show()
    try:
        table = editor._table
        assert table.parentWidget().objectName() == "tbTableSurface"
        assert not table.showGrid() and table.verticalHeader().isHidden()
        assert [table.cellWidget(0, column).property("tbComponentKind") for column in (1, 2, 3)] == [
            "button",
            "button",
            "input",
        ]
        assert (
            editor._btn_delete.property("tbSemanticState") == editor._btn_reset.property("tbSemanticState") == "error"
        )
        table.selectRow(0)
        assert editor._selection_bar.isVisible() and editor._selection_bar.count_label.text() == "已选 1 项"
        editor._btn_down.setFocus()
        QTest.keyClick(editor._btn_down, Qt.Key.Key_Space)
        assert [rule.rule_id for rule in editor.get_rules()] == ["b", "a"]
        assert table.currentRow() == 1
        editor._selection_bar.clear_btn.click()
        assert editor._selection_bar.isHidden() and editor._btn_reset.isVisible() and editor._btn_add.isVisible()
    finally:
        editor.close()


def test_rule_cell_editors_fit_and_keep_selection_through_live_theme_and_font_switches(layout_app):
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(layout_app, create_builtin_registry(), preferences)
    service.start()
    editor = _RuleEditorWidget()
    editor.resize(550, 430)
    editor.show()
    table = editor._table
    table.selectRow(0)
    changes = QSignalSpy(editor.rules_changed)
    try:
        for mode, points in ((ThemeMode.LIGHT, 10), (ThemeMode.DARK, 14), (ThemeMode.LIGHT, 10)):
            result = service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False)
            assert result.status is not ThemeApplyStatus.FAILED
            apply_layout_font(editor, result.snapshot, points)
            settle_layout(layout_app)
            assert editor._selection_bar.isVisible() and table.selectionModel().selectedRows()[0].row() == 0
            for column in (1, 2, 3):
                cell = table.cellWidget(0, column)
                assert cell.font().pointSizeF() == points
                assert table.rowHeight(0) >= cell.minimumSizeHint().height()
            image = table.viewport().grab().toImage()
            assert image.pixelColor(5, image.height() - 3) == result.snapshot.palette.color(QPalette.ColorRole.Base)
        assert not len(changes)
    finally:
        editor.close()
        service.close()


def test_rule_buttons_follow_row_boundaries_and_keep_the_moved_rule_selected() -> None:
    editor = _RuleEditorWidget()
    editor.set_rules([])
    changes = QSignalSpy(editor.rules_changed)
    editor._btn_add.click()
    first = editor.get_rules()[0].rule_id
    editor._table.selectRow(0)
    assert editor._btn_delete.isEnabled()
    assert not editor._btn_up.isEnabled()
    assert not editor._btn_down.isEnabled()
    editor._btn_add.click()
    second = editor.get_rules()[1].rule_id
    assert not editor._btn_up.isEnabled()
    assert editor._btn_down.isEnabled()

    editor._btn_down.click()
    assert [(rule.rule_id, rule.priority) for rule in editor.get_rules()] == [(second, 0), (first, 1)]
    assert [index.row() for index in editor._table.selectionModel().selectedRows()] == [1]
    assert editor._btn_up.isEnabled()
    assert not editor._btn_down.isEnabled()
    editor._btn_up.click()
    assert [rule.rule_id for rule in editor.get_rules()] == [first, second]
    assert [index.row() for index in editor._table.selectionModel().selectedRows()] == [0]
    editor._btn_delete.click()
    assert [rule.rule_id for rule in editor.get_rules()] == [second]
    assert not editor._btn_up.isEnabled()
    assert not editor._btn_down.isEnabled()
    assert editor._btn_delete.isEnabled() == bool(editor._table.selectionModel().selectedRows())
    assert len(changes) == 5

    editor._table.selectRow(0)
    editor.set_rules([])
    assert not any(button.isEnabled() for button in (editor._btn_up, editor._btn_down, editor._btn_delete))
    assert len(changes) == 5
    editor.close()


def test_multiple_selected_rules_use_current_selected_row_for_movement_and_all_for_deletion() -> None:
    editor = _RuleEditorWidget()
    editor.set_rules([ActionRule("a", 0), ActionRule("b", 1), ActionRule("c", 2)])
    changes = QSignalSpy(editor.rules_changed)
    editor._table.selectRow(0)
    selection = editor._table.selectionModel()
    selection.select(
        editor._table.model().index(2, 0),
        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
    )
    assert editor._btn_delete.isEnabled()
    assert not editor._btn_up.isEnabled()
    assert editor._btn_down.isEnabled()
    selection.setCurrentIndex(editor._table.model().index(2, 0), QItemSelectionModel.SelectionFlag.NoUpdate)
    assert editor._btn_up.isEnabled()
    assert not editor._btn_down.isEnabled()
    editor._btn_up.click()
    assert [rule.rule_id for rule in editor.get_rules()] == ["a", "c", "b"]
    selection.select(
        editor._table.model().index(0, 0),
        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
    )
    selection.setCurrentIndex(editor._table.model().index(2, 0), QItemSelectionModel.SelectionFlag.NoUpdate)
    assert not editor._btn_up.isEnabled()
    assert not editor._btn_down.isEnabled()
    editor._btn_delete.click()
    assert [(rule.rule_id, rule.priority) for rule in editor.get_rules()] == [("b", 0)]
    assert len(changes) == 2
    editor.close()


def test_loading_legacy_rules_preserves_priority_order_before_reindexing() -> None:
    _app()
    editor = _RuleEditorWidget()
    editor.set_rules([
        ActionRule("listed-first", 9, {0}, action="skip"),
        ActionRule("priority-first", 1, {0}, action="translate"),
    ])

    rules = editor.get_rules()

    assert [(rule.rule_id, rule.priority) for rule in rules] == [("priority-first", 0), ("listed-first", 1)]
    entry = TranslationEntry("entry", "key", "source", "", 0, "INFO:NAM1|quest")
    assert apply_rules(rules, [entry])[entry.id] == "translate"
    editor.close()


def test_loading_raw_legacy_category_keeps_filter_visible_and_effective() -> None:
    _app()
    editor = _RuleEditorWidget()
    editor.set_rules([ActionRule("legacy", 0, category_filter={"INFO:NAM1"}, action="translate")])

    category = editor._table.cellWidget(0, 2)
    rules = editor.get_rules()

    assert isinstance(category, _CheckableFilterButton)
    assert "兼容原始值：INFO:NAM1" in category.text()
    assert rules[0].category_filter == {"INFO:NAM1"}
    entry = TranslationEntry("entry", "key", "source", "", 0, "INFO:NAM1|quest")
    assert apply_rules(rules, [entry])[entry.id] == "translate"
    editor.close()


def test_user_facing_category_filter_matches_raw_entry_context() -> None:
    entry = TranslationEntry("entry", "key", "source", "", 0, "INFO:NAM1|quest")
    rule = ActionRule("dialogue", 0, category_filter={"对话"}, action="translate")

    assert rule.match(entry)
    assert apply_rules([rule], [entry])[entry.id] == "translate"


def test_mixed_rule_changes_refresh_scope_and_join_autosave_binding() -> None:
    _app()

    class Callbacks:
        def __init__(self) -> None:
            self.estimate_updates = 0
            self.quick_updates = 0

        def update_estimate(self) -> None:
            self.estimate_updates += 1

        def update_quick_run(self) -> None:
            self.quick_updates += 1

        def __getattr__(self, _name):
            return lambda *_args: None

    parent = QWidget()
    callbacks = Callbacks()
    view = AITranslatorView(parent, callbacks)
    saves: list[None] = []
    binding = ConfigAutosaveBinding(view, parent, lambda: saves.append(None), callbacks)
    binding.start()

    view.controls.rule_editor._on_add()
    assert callbacks.estimate_updates == 1
    assert callbacks.quick_updates == 1

    view.controls.order_combo.setCurrentIndex(1)
    assert callbacks.quick_updates == 2
    binding.close()
    assert saves == [None]
    parent.close()
