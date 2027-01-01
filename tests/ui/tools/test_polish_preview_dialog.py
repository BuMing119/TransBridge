from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QPalette
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox, QPushButton
import pytest

from tests.ui.tools.ai_read_projection_support import wait_for
from tests.ui.tools.test_ai_translator_theme_migration import _theme
from transbridge.config.ui_preferences import ThemeMode
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.ui.foundation.accessibility import contrast_ratio
from transbridge.ui.foundation.theme_service import ThemePreference
from transbridge.ui.tools.ai_translator._polish_preview_dialog import _PolishPreviewDialog

_APP = QApplication.instance() or QApplication([])


def _entry(entry_id: str) -> TranslationEntry:
    return TranslationEntry(
        id=entry_id,
        key=f"key-{entry_id}",
        original=f"Original {entry_id}",
        translation=f"当前 {entry_id}",
        stage=1,
        context="DIAL:FULL",
    )


def _result(entry_id: str, *, confidence: float = 0.9) -> SimpleNamespace:
    return SimpleNamespace(
        confidence=confidence,
        issues=(SimpleNamespace(severity="warning", message="措辞问题"),),
        refined_translation=f"纠错 {entry_id}",
        polished_translation=f"最终 {entry_id}",
        verdict="pass",
        note="裁决通过",
    )


@pytest.fixture
def dialog_factory():
    app = QApplication.instance() or QApplication([])
    dialogs = []

    def create(entries, results):
        dialog = _PolishPreviewDialog(entries, results)
        dialogs.append(dialog)
        dialog.show()
        app.processEvents()
        wait_for(lambda: not dialog._loading)
        return dialog

    yield create
    for dialog in dialogs:
        dialog.close()
        dialog.deleteLater()
    app.processEvents()


def test_preview_failure_preserves_choices_and_keeps_actions_disabled(dialog_factory, monkeypatch):
    from transbridge.ui.tools.ai_translator import _polish_preview_dialog

    def fail(_):
        raise ValueError("private diagnostic")

    monkeypatch.setattr(_polish_preview_dialog, "build_preview", fail)
    dialog = dialog_factory([_entry("one")], {"one": _result("one")})
    assert "无法整理" in dialog._stats_lbl.text() and "private" not in dialog._stats_lbl.text()
    assert not dialog._apply_btn.isEnabled() and not dialog._accept_all_btn.isEnabled()
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert not dialog.isVisible()


def test_preview_populates_all_columns_and_connects_click_once() -> None:
    app = QApplication.instance() or QApplication([])
    entries = [_entry("one"), _entry("two")]
    results = {entry.id: _result(entry.id) for entry in entries}
    dialog = _PolishPreviewDialog(entries, results)

    wait_for(lambda: not dialog._loading)
    assert [dialog._model.index(0, col).data() for col in range(6)] == [
        "Original one",
        "当前 one",
        "[warning] 措辞问题",
        "纠错 one",
        "最终 one",
        "pass (0.90)\n裁决通过",
    ]

    dialog._table.clicked.emit(dialog._model.index(0, 4))

    assert dialog.get_results() == {"one": "最终 one", "two": None}
    dialog.close()
    app.processEvents()


def test_candidate_clicks_and_keyboard_choices_are_reversible(dialog_factory) -> None:
    dialog = dialog_factory([_entry("one")], {"one": _result("one")})
    table = dialog._table
    candidate = table.model().index(0, 4)
    choice = table.model().index(0, 6)
    assert choice.data() == "待选择"
    assert "取消勾选保留原译文" in table.model().headerData(6, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole)
    assert choice.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.PartiallyChecked

    for expected in ("最终 one", None, "最终 one"):
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualRect(candidate).center())
        assert dialog.get_results() == {"one": expected}
        assert choice.data() == ("采用候选" if expected else "保留原译文")

    table.setCurrentIndex(choice)
    table.setFocus()
    for expected in (None, "最终 one", None):
        QTest.keyClick(table, Qt.Key.Key_Space)
        assert dialog.get_results() == {"one": expected}
        assert choice.data(Qt.ItemDataRole.CheckStateRole) == (
            Qt.CheckState.Checked if expected else Qt.CheckState.Unchecked
        )


def test_full_text_comparison_reaches_different_tails_without_changing_choices(dialog_factory):
    prefix = "A" * (2 * 1024 * 1024)
    entry = replace(_entry("long"), translation=prefix + "原译文结尾")
    result = _result("long")
    result.polished_translation = prefix + "候选译文结尾"
    result.note = "检查说明\n" + "依据" * 1400 + "说明结尾"
    other = _entry("other")
    dialog = dialog_factory([entry, other], {entry.id: result, other.id: _result(other.id)})
    current, candidate = dialog._comparison.left_field, dialog._comparison.right_field
    for field, text in ((current, entry.translation), (candidate, result.polished_translation)):
        assert field.editor.isReadOnly() and field.pager.isVisible()
        assert len(field.editor.toPlainText()) <= field.page_length
        field.page.setValue(field.page.maximum())
        assert field.editor.toPlainText() == text[field.page_length * (field.page.maximum() - 1) :]
        field.pager.findChild(QPushButton).click()
        assert QApplication.clipboard().text() == text
    assert current.editor.toPlainText() != candidate.editor.toPlainText()
    assert dialog._model.index(0, 5).data(Qt.ItemDataRole.ToolTipRole).endswith(result.note)
    dialog._details.setCurrentWidget(dialog._evidence)
    assert result.note in dialog._evidence.editor.toPlainText()
    dialog._table.setCurrentIndex(dialog._model.index(1, 0))
    assert current.editor.toPlainText() == other.translation and current.pager.isHidden()
    assert candidate.editor.toPlainText() == "最终 other"
    assert dialog.get_results() == {entry.id: None, other.id: None}


def test_open_comparison_keeps_choice_and_paints_readable_text_across_theme_switches(tmp_path):
    service, theme_view = _theme(_APP, tmp_path)
    entry = replace(_entry("one"), translation="MMMM Current")
    result = _result("one")
    result.polished_translation = "MMMM Candidate"
    dialog = _PolishPreviewDialog([entry], {entry.id: result}, theme_view=theme_view)
    try:
        dialog.show()
        wait_for(lambda: not dialog._loading)
        dialog._table.clicked.emit(dialog._model.index(0, 4))
        for mode in (ThemeMode.LIGHT, ThemeMode.DARK, ThemeMode.LIGHT):
            snapshot = service.set_preference(ThemePreference(mode), persist=False).snapshot
            _APP.processEvents()
            assert dialog.get_results() == {"one": result.polished_translation}
            assert dialog._table.currentIndex().row() == 0
            for field in (dialog._comparison.left, dialog._comparison.right):
                pixels = field.viewport().grab().toImage()
                background = pixels.pixelColor(pixels.width() // 2, pixels.height() // 2)
                assert background == snapshot.palette.color(QPalette.ColorRole.Midlight)
                scale = pixels.devicePixelRatio()
                assert any(
                    contrast_ratio(pixels.pixelColor(x, y).name(), background.name()) >= 4.5
                    for y in range(round((field.fontMetrics().height() + 6) * scale))
                    for x in range(round((field.fontMetrics().horizontalAdvance("MMMM") + 12) * scale))
                )
    finally:
        dialog.close()
        dialog.deleteLater()
        theme_view.close()
        service.close()


def test_explicit_checkbox_can_adopt_a_pending_candidate_with_mouse(dialog_factory) -> None:
    dialog = dialog_factory([_entry("one")], {"one": _result("one")})
    table = dialog._table
    choice = table.model().index(0, 6)
    rect = table.visualRect(choice)
    point = rect.center()
    point.setX(rect.left() + 10)

    for expected in ("最终 one", None, "最终 one"):
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=point)
        assert dialog.get_results() == {"one": expected}


def test_bulk_choices_restore_rejected_candidates_but_never_accept_failures(dialog_factory) -> None:
    entries = [_entry(name) for name in ("one", "failed", "missing")]
    dialog = dialog_factory(entries, {"one": _result("one"), "failed": _result("failed", confidence=0)})
    expected_adopted = {"one": "最终 one", "failed": None, "missing": None}
    expected_preserved = dict.fromkeys(expected_adopted)

    for button, expected in (
        (dialog._accept_all_btn, expected_adopted),
        (dialog._reject_all_btn, expected_preserved),
        (dialog._accept_all_btn, expected_adopted),
        (dialog._reject_all_btn, expected_preserved),
    ):
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        assert dialog.get_results() == expected
        assert "失败 2" in dialog._stats_lbl.text()

    table = dialog._table
    for row in (1, 2):
        choice = table.model().index(row, 6)
        assert choice.data() == "生成失败"
        assert not table.model().flags(choice) & Qt.ItemFlag.ItemIsEnabled
        assert not table.model().flags(choice) & Qt.ItemFlag.ItemIsUserCheckable
        QTest.mouseClick(
            table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualRect(table.model().index(row, 4)).center()
        )
        table.setCurrentIndex(choice)
        QTest.keyClick(table, Qt.Key.Key_Space)
        assert dialog.get_results() == expected_preserved


def test_unreviewed_choices_still_require_confirmation_and_keep_original(dialog_factory, monkeypatch) -> None:
    dialog = dialog_factory([_entry("one")], {"one": _result("one")})
    prompts = []

    def decline(*args):
        prompts.append(args[2])
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", decline)
    QTest.mouseClick(dialog._apply_btn, Qt.MouseButton.LeftButton)
    assert dialog.isVisible()
    assert len(prompts) == 1 and "1 条未处理" in prompts[0]
    assert dialog.get_results() == {"one": None}

    QTest.mouseClick(dialog._reject_all_btn, Qt.MouseButton.LeftButton)
    QTest.mouseClick(dialog._apply_btn, Qt.MouseButton.LeftButton)
    assert dialog.result() == dialog.DialogCode.Accepted
    assert len(prompts) == 1
    assert dialog.get_results() == {"one": None}


def test_enter_in_preview_table_does_not_change_bulk_choices_or_apply(dialog_factory):
    entries = [_entry("one"), _entry("two")]
    dialog = dialog_factory(entries, {entry.id: _result(entry.id) for entry in entries})
    dialog._table.setCurrentIndex(dialog._model.index(0, 0))
    dialog._table.setFocus()
    before = dict(dialog._row_status)

    for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
        QTest.keyClick(dialog._table, key)

    assert dialog.isVisible()
    assert dialog._row_status == before
    assert dialog.get_results() == {"one": None, "two": None}

    dialog._reject_all_btn.setFocus()
    QTest.keyClick(dialog._reject_all_btn, Qt.Key.Key_Return)
    dialog._table.setCurrentIndex(dialog._model.index(0, 6))
    dialog._table.setFocus()
    QTest.keyClick(dialog._table, Qt.Key.Key_Space)
    QTest.keyClick(dialog._table, Qt.Key.Key_Return)
    assert dialog.get_results() == {"one": "最终 one", "two": None}
    dialog._apply_btn.setFocus()
    QTest.keyClick(dialog._apply_btn, Qt.Key.Key_Return)
    assert dialog.result() == dialog.DialogCode.Accepted


def test_escape_cancels_preview_and_declines_unreviewed_apply(dialog_factory):
    dialog = dialog_factory([_entry("one")], {"one": _result("one")})
    prompts = []

    def decline_prompt():
        prompt = QApplication.activeModalWidget()
        prompts.append(prompt)
        QTest.keyClick(prompt, Qt.Key.Key_Escape)

    dialog._apply_btn.setFocus()
    QTimer.singleShot(0, decline_prompt)
    QTest.keyClick(dialog._apply_btn, Qt.Key.Key_Return)
    assert len(prompts) == 1
    assert dialog.isVisible()
    assert dialog.get_results() == {"one": None}
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert dialog.result() == dialog.DialogCode.Rejected
    assert not dialog.isVisible()


def test_preview_table_arrows_review_cells_and_tab_reaches_actions(dialog_factory):
    dialog = dialog_factory([_entry("one")], {"one": _result("one")})
    table = dialog._table
    cancel = next(button for button in dialog.findChildren(QPushButton) if button.text() == "取消")
    table.setCurrentIndex(table.model().index(0, 0))
    table.setFocus()
    QTest.keyClick(table, Qt.Key.Key_Right)
    assert table.currentIndex().column() == 1
    QTest.keyClick(table, Qt.Key.Key_Tab)
    assert cancel.hasFocus()
    QTest.keyClick(cancel, Qt.Key.Key_Tab)
    assert dialog._apply_btn.hasFocus()
    QTest.keyClick(dialog._apply_btn, Qt.Key.Key_Backtab)
    assert cancel.hasFocus()
    QTest.keyClick(cancel, Qt.Key.Key_Backtab)
    assert table.hasFocus()
    assert table.currentIndex().column() == 1
    assert dialog.get_results() == {"one": None}
