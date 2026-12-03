"""Keyboard and narrow-window behavior of the Workbench selection actions."""

from types import SimpleNamespace

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPalette
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget

from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.converter.translation_entry import STAGE_UNTRANSLATED, TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.ui import context as context_module
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.theme_service import ThemeService
from transbridge.ui.workbench.selection_actions_bar import SelectionActionsBar
from transbridge.ui.workbench.step2 import Step2PreviewWidget

_APP = QApplication.instance() or QApplication([])


def test_selection_wraps_at_14pt_with_five_digit_count_and_retains_keyboard_order() -> None:
    original_style, original_palette = _APP.styleSheet(), QPalette(_APP.palette())
    prefs = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.DARK, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(_APP, create_builtin_registry(), prefs)
    service.start()
    host = QWidget()
    try:
        host.setStyleSheet("QPushButton, QLabel { font-size: 14pt; }")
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
        _APP.processEvents()
        buttons = (bar._ai_btn, bar._translated_btn, bar._doubt_btn, bar._label_btn, bar._clear_btn)
        assert buttons[0].font().pointSize() == 14
        assert host.width() == 500 and bar._count_label.text() == "已选 99999 条"
        assert buttons[-1].y() > buttons[0].y()
        assert all(bar.rect().contains(button.geometry()) for button in buttons)
        assert bar._clear_btn.sizeHint().width() < ordinary.sizeHint().width()
        assert bar._clear_btn.height() >= max(24, bar._clear_btn.fontMetrics().height())
        bar._ai_btn.setFocus()
        for before, after in zip(buttons, buttons[1:]):
            QTest.keyClick(before, Qt.Key.Key_Tab)
            assert after.hasFocus()
        QTest.keyClick(bar._label_btn, Qt.Key.Key_Space)
        assert anchors == [bar._label_btn]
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
