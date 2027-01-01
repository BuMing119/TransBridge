"""The FOMOD picker accepts one local archive without launching a task."""

from pathlib import Path
from types import SimpleNamespace

from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PyQt6.QtGui import QDragEnterEvent, QDropEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
import pytest

from tests.ui.responsive_layout_support import apply_layout_font, settle_layout, themed_layout_app as themed_layout_app
from tests.ui.tools.smart_assistant.test_theme_migration import _snapshot
from transbridge.ui.foundation.model import ThemeScheme
from transbridge.ui.tools.fomod.fomod_panel import FomodPanel


@pytest.fixture
def picker(layout_app):
    panel = FomodPanel(SimpleNamespace(task_store=True))
    panel.resize(870, 610)
    panel.show()
    settle_layout(layout_app)
    yield panel
    panel.close()
    panel.deleteLater()
    settle_layout(layout_app)


def _drop(target, urls, action=Qt.DropAction.CopyAction):
    mime = QMimeData()
    mime.setUrls(urls)
    args = (action, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    drag = QDragEnterEvent(QPoint(2, 2), *args)
    QApplication.sendEvent(target, drag)
    if not drag.isAccepted():
        return False
    drop = QDropEvent(QPointF(2, 2), *args)
    QApplication.sendEvent(target, drop)
    return drop.isAccepted()


def test_archive_drop_ignores_invalid_inputs_and_only_prefills_a_valid_path(picker):
    target = picker._archive_drop
    source = QUrl.fromLocalFile("D:/mods/Skyrim Weapons.7Z")
    assert not _drop(target, [source, source])
    assert not _drop(target, [QUrl("https://example.org/a.zip")])
    assert not _drop(target, [QUrl.fromLocalFile("D:/mods/Skyrim.esp")])
    assert not _drop(target, [source], Qt.DropAction.MoveAction)
    assert not picker._new_edit.text()
    assert _drop(target, [source])
    assert picker._new_edit.text() == source.toLocalFile()
    assert picker._new_edit.isVisible()
    assert target.title.full_text == "Skyrim Weapons.7Z"
    assert Path(picker._out_edit.text()).name == "Skyrim Weapons-translated.zip"
    assert picker._run_btn.isEnabled() and picker._plan_dialog is None and picker._worker is None
    picker._form_body.setEnabled(False)
    assert not _drop(target, [QUrl.fromLocalFile("D:/mods/Other.rar")])
    assert picker._new_edit.text() == source.toLocalFile()


def test_picker_works_from_keyboard_and_paths_can_be_replaced(picker, monkeypatch, layout_app):
    requests = []

    def choose(*_args):
        requests.append("pick")
        return "D:/mods/Items.zip", ""

    monkeypatch.setattr("PyQt6.QtWidgets.QFileDialog.getOpenFileName", choose)
    picker._path_toggle.setFocus()
    QTest.keyClick(picker._path_toggle, Qt.Key.Key_Space)
    assert picker._new_edit.isVisible() and picker._new_edit.hasFocus()
    QTest.keyClicks(picker._new_edit, "D:/installed/Weapons.rar")
    assert picker._archive_drop.title.full_text == "Weapons.rar"
    assert requests == []
    picker._archive_drop.setFocus()
    QTest.keyClick(picker._archive_drop, Qt.Key.Key_Return)
    assert requests == ["pick"]
    assert picker._archive_drop.title.full_text == "Items.zip"
    picker._new_edit.clear()
    settle_layout(layout_app)
    assert picker._path_toggle.isVisible() and not picker._run_btn.isEnabled()


def test_form_reflows_without_hiding_the_main_action_or_clipping_the_drop_target(picker, layout_app):
    assert picker._form_scroll.verticalScrollBar().maximum() == 0
    assert picker._archive_drop.isVisible() and picker._path_toggle.isVisible()
    assert not picker._update_body.isVisible()
    assert not picker._advanced_body.isVisible()
    assert picker._lang_combo.currentData() not in picker._lang_combo.currentText()
    apply_layout_font(picker, _snapshot(ThemeScheme.LIGHT, 1), 14)
    picker.resize(500, 480)
    settle_layout(layout_app)
    assert picker._form_scroll.horizontalScrollBar().maximum() == 0
    assert picker._archive_drop.rect().contains(picker._path_toggle.geometry())
    assert picker._archive_drop.rect().contains(picker._archive_drop.title.geometry())
    assert picker._lang_combo.mapTo(picker._form_body, QPoint()).y() > picker._archive_drop.geometry().bottom()
    for toggle, body in (
        (picker._update_toggle, picker._update_body),
        (picker._advanced_toggle, picker._advanced_body),
    ):
        toggle.click()
        settle_layout(layout_app)
        viewport = picker._form_scroll.viewport()
        assert viewport.rect().contains(body.rect().translated(body.mapTo(viewport, QPoint())))


def test_optional_inputs_are_visible_on_demand_and_preserved_on_collapse(picker):
    picker._update_toggle.click()
    assert picker._old_edit.isVisible() and picker._original_edit.isVisible() and picker._history_btn.isVisible()
    picker._old_edit.setText("D:/mods/old-zh.zip")
    picker._original_edit.setText("D:/mods/old.zip")
    picker._update_toggle.click()
    assert picker._old_edit.text().endswith("old-zh.zip")
    assert "汉化包" in picker._update_toggle.summary.text()
    assert "原版 MOD" in picker._update_toggle.summary.text()
    picker._update_toggle.click()
    picker._old_edit.clear()
    picker._original_edit.clear()
    assert not picker._update_toggle.summary.text()
    picker._advanced_toggle.click()
    picker._preset_combo.setCurrentText("仅插件")
    assert picker._collect_rules().scope == "plugins"
    picker._advanced_toggle.click()
    assert "仅插件" in picker._filter_summary.text()


def test_ai_and_review_toggles_show_the_actual_setting(picker):
    for control, initial in ((picker._ai_check, True), (picker._review_check, False)):
        assert control.isChecked() == initial
        assert control.text() == ("已开启" if initial else "已关闭")
        control.setFocus()
        QTest.keyClick(control, Qt.Key.Key_Space)
        assert control.isChecked() != initial
        assert control.text() == ("已关闭" if initial else "已开启")
    assert picker._plan_dialog is None and picker._worker is None
