"""Keyboard and narrow-window behavior of the Workbench selection actions."""

from types import SimpleNamespace

from PyQt6.QtCore import QPoint, Qt, QTimer
from PyQt6.QtGui import QPalette
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget
import pytest

from tests.ui.responsive_layout_support import settle_layout
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.converter.translation_entry import STAGE_UNTRANSLATED, TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.ui import context as context_module
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.theme_service import ThemeService
from transbridge.ui.workbench.selection_actions_bar import SelectionActionsBar
from transbridge.ui.workbench.step2 import Step2PreviewWidget
from transbridge.ui.workbench.widget import WorkbenchWidget

_APP = QApplication.instance() or QApplication([])


def test_selection_overflows_at_14pt_with_five_digit_count_and_retains_keyboard_actions(own_window) -> None:
    original_style, original_palette = _APP.styleSheet(), QPalette(_APP.palette())
    prefs = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.DARK, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(_APP, create_builtin_registry(), prefs)
    service.start()
    host = own_window(QWidget())
    try:
        host.setStyleSheet("QPushButton, QToolButton, QLabel { font-size: 14pt; }")
        host.resize(500, 300)
        layout = QVBoxLayout(host)
        bar = SelectionActionsBar(host)
        layout.addWidget(bar)
        layout.addStretch()
        ordinary = QPushButton("取消选择", host)
        ComponentStyle.apply_static(ordinary, ComponentKind.BUTTON)
        ordinary.hide()
        bar.update_selection(99999, ai_enabled=True, edit_enabled=True)
        anchors = []
        bar.label_menu_requested.connect(anchors.append)
        host.show()
        settle_layout(_APP)
        buttons = (bar._ai_btn, bar._translated_btn, bar._doubt_btn, bar._label_btn, bar._clear_btn)
        assert buttons[0].font().pointSize() == 14
        assert host.width() == 500 and bar._count_label.text() == "已选 99999 条"
        assert bar.more_button.isVisible() and bar._label_btn.isHidden()
        visible = [button for button in (*buttons, bar.more_button) if button.isVisible()]
        assert max(button.geometry().top() for button in visible) <= min(
            button.geometry().bottom() for button in visible
        )
        assert all(bar.rect().contains(button.geometry()) for button in visible)
        assert bar._clear_btn.sizeHint().width() < ordinary.sizeHint().width()
        assert bar._clear_btn.height() >= max(24, bar._clear_btn.fontMetrics().height())
        tab_order = [button for button in (*buttons[:-1], bar.more_button, bar._clear_btn) if button.isVisible()]
        tab_order[0].setFocus()
        for before, after in zip(tab_order, tab_order[1:]):
            QTest.keyClick(before, Qt.Key.Key_Tab)
            assert after.hasFocus()

        def choose_label():
            menu = bar.more_button.menu()
            label_action = next((action for action in menu.actions() if action.text() == bar._label_btn.text()), None)
            if label_action is not None:
                menu.setActiveAction(label_action)
                QTest.keyClick(menu, Qt.Key.Key_Return)
            else:
                menu.close()

        bar.more_button.setFocus()
        QTimer.singleShot(0, choose_label)
        QTest.keyClick(bar.more_button, Qt.Key.Key_Space)
        assert anchors == [bar.more_button]
        bar.update_selection(99999, ai_enabled=False, edit_enabled=False)
        assert all(not button.isEnabled() for button in buttons[:3])
        assert all(button.isEnabled() for button in buttons[3:])
        bar.update_selection(0, ai_enabled=True, edit_enabled=True)
        assert layout.itemAt(0).isEmpty()
    finally:
        host.close()
        service.close()
        _APP.setStyleSheet(original_style)
        _APP.setPalette(original_palette)


def test_clearing_selection_from_the_keyboard_returns_focus_to_the_table(monkeypatch):
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: SimpleNamespace(token=""))
    context = context_module.AppContext()
    widget = Step2PreviewWidget(context)
    try:
        entry = TranslationEntry("id", "key", "Original", "", STAGE_UNTRANSLATED, "RACE:FULL")
        context.add_slot(
            "demo", context_module.CollectionSlot(label="Demo", collection=TranslationEntryCollection([entry]))
        )
        widget.resize(900, 600)
        widget.show()
        _APP.processEvents()
        widget._table.select_rows((0,), select=True)
        clear = widget._selection_bar._clear_btn
        clear.setFocus()
        assert clear.hasFocus()
        QTest.keyClick(clear, Qt.Key.Key_Space)
        _APP.processEvents()
        assert widget._selection_bar.isHidden() and widget._table.hasFocus()
        assert not widget.selected_row_entry_ids()
    finally:
        widget.close()


@pytest.mark.parametrize(("width", "point_size"), [(1050, 10), (620, 14)])
def test_workbench_selection_keeps_table_header_first_row_and_height(own_window, monkeypatch, width, point_size):
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: SimpleNamespace(token=""))
    context = context_module.AppContext()
    entries = [TranslationEntry(str(i), f"key-{i}", "Original", "", STAGE_UNTRANSLATED, "RACE:FULL") for i in range(10)]
    host = own_window(WorkbenchWidget(context))
    context.add_slot(
        "demo", context_module.CollectionSlot(label="Demo", collection=TranslationEntryCollection(entries))
    )
    host.setStyleSheet(f"QPushButton, QToolButton, QLabel {{ font-size: {point_size}pt; }}")
    host.resize(width, 700)
    host.show()
    settle_layout(_APP)
    table = host.preview._table
    header = table.horizontalHeader()
    first_index = table.model().index(0, 1)

    def geometry():
        return (
            header.mapTo(host, QPoint()).y(),
            table.viewport().mapTo(host, table.visualRect(first_index).topLeft()).y(),
            table.height(),
            table.viewport().height(),
        )

    before = geometry()
    for row in (0, 1, 2):
        table.select_rows((row,), select=True)
        settle_layout(_APP)
        assert geometry() == before
    bar = host.preview._selection_bar
    assert bar.count_label.full_text == "已选 3 条"
    if point_size == 14:
        assert table.width() < 740
        assert bar.more_button.isVisible()
    bar._clear_btn.click()
    settle_layout(_APP)
    assert not table.selectionModel().hasSelection()
    assert geometry() == before
    host.close()
