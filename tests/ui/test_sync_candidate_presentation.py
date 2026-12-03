"""Cloud and local sync previews keep complete text, colours and distinct selection policies."""

from dataclasses import replace
from math import ceil
from types import SimpleNamespace

from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QTextDocument
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QDialogButtonBox, QFrame, QPlainTextEdit, QPushButton, QTextEdit
import pytest

from tests.dialogue_support import dialogue_entry
from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.converter.translation_entry import STAGE_HIDDEN, STAGE_LABELS, STAGE_LOCKED
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.ui.dialogue.consistency import sync_candidates
from transbridge.ui.dialogue.editing import content_scope
from transbridge.ui.dialogue.sync_dialog import SyncTranslationDialog
from transbridge.ui.foundation.accessibility import ContrastRole, contrast_ratio
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.theme_service import ThemePreference, ThemeService
from transbridge.ui.paratranz.string_dialogs import _BatchStageDialog, _SyncTranslationDialog
from transbridge.ui.paratranz.string_navigation import sync_candidates as cloud_candidates
from transbridge.ui.workbench.stage_row_palette import stage_palette_for_scheme

_ORIGINAL = "original <b>literal</b>\n" * 24 + "end"
_TARGET = "new <i>translation</i>\n" * 24 + "end"
_PREFIX = "same beginning <b>\n" * 32


def _dialog(cloud):
    stages = (*STAGE_LABELS, 1)
    if cloud:
        rows = [
            {"id": i, "key": f"key-{i}", "stage": stage, "translation": _PREFIX + str(i)}
            for i, stage in enumerate(stages)
        ]
        return _SyncTranslationDialog(rows, _ORIGINAL, _TARGET, 9)

    source = replace(dialogue_entry(), original=_ORIGINAL, translation=_TARGET)
    others = [
        replace(dialogue_entry(form=f"{i:08X}"), original=_ORIGINAL, translation=_PREFIX + str(i), stage=stage)
        for i, stage in enumerate(stages)
    ]
    context = SimpleNamespace(
        collection=TranslationEntryCollection([source, *others]), active_key="fixture.esp", active_version_identity=None
    )
    pending = {(content_scope(context), others[2].identity): True}
    return SyncTranslationDialog(sync_candidates(context, source.identity, _TARGET, pending), _ORIGINAL, _TARGET)


def _cell_image(table, row, column):
    item = table.item(row, column)
    table.scrollToItem(item)
    image = table.viewport().grab().toImage()
    rect = QRectF(table.visualItemRect(item))
    scale = image.devicePixelRatio()
    return image.copy(QRectF(rect.topLeft() * scale, rect.size() * scale).toAlignedRect())


def _visible_tooltip(widget_or_item):
    text = widget_or_item.toolTip()
    if not Qt.mightBeRichText(text):
        return text
    document = QTextDocument()
    document.setHtml(text)
    return document.toPlainText()


@pytest.mark.parametrize("cloud", [True, False], ids=["paratranz", "dialogue"])
def test_full_text_and_all_stage_rows_survive_theme_switch(layout_app, cloud):
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(layout_app, create_builtin_registry(), preferences)
    service.start()
    dialog = _dialog(cloud)
    table = dialog._table if cloud else dialog.table
    column = 1 if cloud else 2
    dialog.resize(780, 640)
    dialog.show()
    try:
        assert table.property("tbComponentKind") == "table"
        assert table.parent().objectName() == "tbTableSurface"
        assert len(dialog.findChildren(QFrame, "tbTableSurface")) == 1
        assert not table.showGrid() and not table.alternatingRowColors() and table.verticalHeader().isHidden()
        fields = [
            field
            for field in dialog.findChildren(QTextEdit if cloud else QPlainTextEdit)
            if field.accessibleName() != "当前候选译文"
        ]
        assert [field.toPlainText() for field in fields] == [_ORIGINAL, _TARGET]
        assert all(field.isReadOnly() and field.property("tbComponentKind") == "input" for field in fields)
        assert all(_visible_tooltip(field) == field.toPlainText() for field in fields)
        assert all(button.property("tbComponentKind") == "button" for button in dialog.findChildren(QPushButton))
        submit = (
            dialog._sync_btn if cloud else dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
        )
        assert submit.property("tbSemanticState") == "primary"
        for row in range(table.rowCount()):
            item = table.item(row, column)
            assert item.text() == _visible_tooltip(item) == _PREFIX + str(row)
        for mode in (ThemeMode.LIGHT, ThemeMode.DARK):
            snapshot = service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False).snapshot
            settle_layout(layout_app)
            for field in fields:
                rendered = field.viewport().grab().toImage()
                background = rendered.pixelColor(rendered.width() - 3, 3)
                assert background == snapshot.palette.midlight().color()
                assert any(
                    contrast_ratio(rendered.pixelColor(x, y).getRgb(), background.getRgb())
                    >= ContrastRole.TEXT.minimum_ratio
                    for y in range(min(rendered.height(), round(30 * rendered.devicePixelRatio())))
                    for x in range(min(rendered.width(), round(120 * rendered.devicePixelRatio())))
                )
            table.clearSelection()
            palette = stage_palette_for_scheme(mode == ThemeMode.DARK)
            for row, stage in enumerate(STAGE_LABELS):
                cell = _cell_image(table, row, 0)
                style = palette.stages[stage]
                background = style.row_background or table.palette().base().color()
                y, scale = cell.height() // 2, cell.devicePixelRatio()
                for x in (0, 1, 2):
                    assert cell.pixelColor(round(x * scale), y) == (style.accent_bar or background)
                assert cell.pixelColor(ceil(3 * scale), y) == background
                if stage == STAGE_HIDDEN:
                    text_cell = _cell_image(table, row, column)
                    assert style.muted_text.rgb() in {
                        text_cell.pixel(x, y) for y in range(text_cell.height()) for x in range(text_cell.width())
                    }
            # Apart from their last character these two cells have identical text, stage and geometry.
            assert _cell_image(table, 1, column) != _cell_image(table, table.rowCount() - 1, column)
        checks = [table.item(row, 0).checkState() for row in range(table.rowCount())]
        dialog.activateWindow()
        table.setFocus()
        table.setCurrentCell(0, column)
        QTest.keyClick(table, Qt.Key.Key_Down)
        settle_layout(layout_app)
        preview = next(
            field for field in dialog.findChildren(QPlainTextEdit) if field.accessibleName() == "当前候选译文"
        )
        assert table.currentRow() == 1 and preview.toPlainText() == _PREFIX + "1"
        QTest.keyClick(table, Qt.Key.Key_V, Qt.KeyboardModifier.AltModifier)
        assert preview.hasFocus() and preview.isReadOnly() and preview.property("tbReadOnlyField")
        QTest.keyClick(preview, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(preview, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        assert layout_app.clipboard().text() == _PREFIX + "1"
        assert checks == [table.item(row, 0).checkState() for row in range(table.rowCount())]
    finally:
        dialog.close()
        dialog.deleteLater()
        settle_layout(layout_app)
        service.close()


def test_local_review_and_protection_and_cloud_check_all(layout_app):
    local = _dialog(False)
    rows = [{"id": number, "stage": stage, "original": _ORIGINAL} for number, stage in enumerate(STAGE_LABELS)]
    saved = {"id": 1000, "original": _ORIGINAL}
    eligible = cloud_candidates(rows, saved, STAGE_LOCKED)
    cloud = _SyncTranslationDialog(eligible, _ORIGINAL, _TARGET, STAGE_LOCKED)
    try:
        assert [candidate.draft.before.stage for candidate in local.selected_candidates()] == [0, 1, 1]
        for row, stage in enumerate(STAGE_LABELS):
            check = local.table.item(row, 0)
            if stage in (2, STAGE_HIDDEN, STAGE_LOCKED):
                assert not check.flags() & Qt.ItemFlag.ItemIsUserCheckable
                assert check.toolTip() and check.toolTip() in local.table.item(row, 3).text()
                check.setCheckState(Qt.CheckState.Checked)
            elif stage in (3, 5):
                assert check.checkState() == Qt.CheckState.Unchecked
                check.setCheckState(Qt.CheckState.Checked)
        assert [candidate.draft.before.stage for candidate in local.selected_candidates()] == [0, 1, 3, 5, 1]
        assert cloud.get_selected_ids() == [0, 1, 2, 3, 4]
        controls = {button.text(): button for button in cloud.findChildren(QPushButton)}
        controls["全不选"].click()
        assert cloud.get_selected_ids() == [] and not cloud._sync_btn.isEnabled()
        controls["全选"].click()
        cloud._table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
        assert cloud.get_selected_ids() == [1, 2, 3, 4] and cloud._sync_btn.isEnabled()
    finally:
        for dialog in (local, cloud):
            dialog.close()
            dialog.deleteLater()
        settle_layout(layout_app)


def test_batch_stage_confirmation_keeps_allowed_stages_and_default_action(layout_app):
    dialog = _BatchStageDialog(3, (1, 3, 5))
    try:
        assert dialog._stage_combo.property("tbComponentKind") == "input"
        dialog._stage_combo.setCurrentIndex(1)
        assert dialog.get_stage() == 3
        buttons = {button.text(): button for button in dialog.findChildren(QPushButton)}
        assert all(button.property("tbComponentKind") == "button" for button in buttons.values())
        assert buttons["更新"].isDefault() and buttons["更新"].property("tbSemanticState") == "primary"
        buttons["更新"].click()
        assert dialog.result() == dialog.DialogCode.Accepted
    finally:
        dialog.deleteLater()
        settle_layout(layout_app)


def test_candidate_preview_wraps_prose_and_scrolls_a_long_token_without_splitting_it(layout_app):
    prose = "A normal sentence. " * 150
    token = "x" * 100_000
    dialog = _SyncTranslationDialog(
        [{"id": 1, "translation": prose}, {"id": 2, "translation": token}], _ORIGINAL, _TARGET, 1
    )
    dialog.show()
    try:
        settle_layout(layout_app)
        preview = dialog.findChild(QPlainTextEdit)
        assert preview.toPlainText() == prose
        assert preview.document().firstBlock().layout().lineCount() > 1
        assert preview.horizontalScrollBar().maximum() == 0
        dialog._table.setCurrentCell(1, 1)
        settle_layout(layout_app)
        assert preview.document().firstBlock().layout().lineCount() == 1
        assert preview.horizontalScrollBar().maximum() > 0
        preview.selectAll()
        assert preview.textCursor().selectedText() == token
    finally:
        dialog.close()
        dialog.deleteLater()
        settle_layout(layout_app)


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Escape])
def test_cloud_modal_initial_focus_and_default_action(layout_app, key):
    dialog = _SyncTranslationDialog([{"id": 17, "translation": "old"}], "original", "target", 1)
    focused = []

    def press_key():
        dialog.activateWindow()
        settle_layout(layout_app)
        focused.append(layout_app.focusWidget())
        QTest.keyClick(layout_app.focusWidget() or dialog, key)

    QTimer.singleShot(0, press_key)
    try:
        expected = dialog.DialogCode.Accepted if key == Qt.Key.Key_Return else dialog.DialogCode.Rejected
        assert dialog.exec() == expected
        assert focused == [dialog._sync_btn]
        assert dialog.get_selected_ids() == [17]
    finally:
        dialog.deleteLater()
        settle_layout(layout_app)
