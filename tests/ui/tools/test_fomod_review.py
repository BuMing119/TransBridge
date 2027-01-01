"""Review decisions must stay with their fields across filters, tabs and retry."""

from PyQt6.QtCore import QBuffer, QIODevice, Qt
from PyQt6.QtGui import QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QDialog, QStackedWidget, QStyle, QStyleOptionComboBox
import pytest

from tests.ui.responsive_layout_support import apply_layout_font, settle_layout, themed_layout_app as themed_layout_app
from tests.ui.tools.smart_assistant.test_theme_migration import _snapshot
from transbridge.application.fomod.review import ReviewReport, ReviewRow
from transbridge.ui.foundation.model import ThemeScheme
from transbridge.ui.tools.fomod.review_dialog import ReviewDialog


def _show(layout_app, own_window, report, **kwargs):
    dialog = own_window(ReviewDialog(report, **kwargs))
    dialog.show()
    settle_layout(layout_app)
    return dialog


def _image():
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image = QImage(480, 360, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.blue)
    assert image.save(buffer, "PNG")
    return bytes(buffer.data())


def test_batch_only_applies_matching_candidates_to_selected_rows(layout_app, own_window):
    rows = (
        ReviewRow("a", "plugin", "A.esp", "Blade", source="inferred", candidates=("刀",)),
        ReviewRow("b", "plugin", "B.esp", "Blade", source="inferred", candidates=("剑",)),
        ReviewRow("c", "plugin", "C.esp", "Shield", source="changed", candidates=("盾",)),
    )
    dialog = _show(layout_app, own_window, ReviewReport(rows))
    dialog.entries.selectAll()
    assert dialog.editor.actions.isHidden()
    dialog.query.setText("Blade")
    dialog.entries.selectAll()
    dialog.editor.use.click()
    assert set(dialog.decisions) == {rows[0].decide("use", "刀"), rows[1].decide("use", "剑")}
    assert "待确认 1" in dialog.summary.text()
    dialog.continue_button.click()
    assert dialog.result() != QDialog.DialogCode.Accepted
    assert dialog.editor.original.toPlainText() == "Shield"
    dialog.query.setText("C.esp")
    dialog.editor.keep.click()
    assert dialog.decisions[-1] == rows[2].decide("keep")
    dialog.editor.revert.click()
    assert len(dialog.decisions) == 2
    dialog.editor.translate.click()
    assert dialog.decisions[-1] == rows[2].decide("translate")
    dialog.query.setText("missing")
    assert not dialog.editor.actions.isVisible()
    dialog.continue_button.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert not dialog.retry_failed and not dialog.save_personal


def test_pair_requires_an_explicit_list_choice(layout_app, own_window):
    row = ReviewRow("p", "pair", "A.esp", "A.esp", source="conflict", candidates=("1/A.esp", "2/A.esp"))
    dialog = _show(layout_app, own_window, ReviewReport((row,)))
    assert dialog.editor.text.isReadOnly()
    assert not dialog.editor.use.isEnabled() and not dialog.editor.translate.isEnabled()
    dialog.editor.candidates.activated.emit(2)
    assert not dialog.decisions
    dialog.editor.use.click()
    assert dialog.decisions == (row.decide("use", "2/A.esp"),)


@pytest.mark.parametrize("size", [9, 14])
def test_tree_edits_update_table_and_output_preview_is_read_only(layout_app, own_window, size):
    row = ReviewRow(
        "red",
        "xml",
        "fomod/ModuleConfig.xml",
        "Red",
        source="inferred",
        candidates=("红色",),
        context="Color > Select one > Red > 选项名称",
        image="fomod/images/red.png",
        reference="Red.esp",
    )
    files = ({"action": "keep", "path": "Red.esp", "size": 2048, "reason": "plugin-essential"},)
    dialog = _show(layout_app, own_window, ReviewReport((row,), files, {row.image: _image()}))
    apply_layout_font(dialog, _snapshot(ThemeScheme.LIGHT, 1), size)
    dialog.resize(780, 510)
    dialog.tabs.setCurrentIndex(1)
    settle_layout(layout_app)
    assert dialog.width() <= 780
    assert dialog.tree.current_row() == row
    assert dialog.installer.image.pixmap().height() <= 170
    assert not dialog.installer.image.pixmap().isNull()
    assert "Red.esp" in dialog.editor.details.full_text
    QTest.keyClick(dialog.tree, Qt.Key.Key_F2)
    assert dialog.editor.text.hasFocus()
    dialog.editor.text.setPlainText("深红色")
    assert dialog.tree.currentItem().text(0) == "深红色"
    assert dialog.model.index(0, 3).data() == "深红色"
    dialog.tabs.setCurrentIndex(2)
    assert not dialog.editor.isVisible()
    assert dialog.files.model().index(0, 1).data() == "Red.esp"
    assert dialog.files.model().index(0, 3).data() == "2.0 KB"
    dialog.tabs.setCurrentIndex(0)
    assert dialog.editor.text.toPlainText() == "深红色"
    dialog.reject()
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert not dialog.report.rows[0].translation


def test_keyboard_accept_goes_to_next_and_malformed_image_is_not_loaded(layout_app, own_window):
    row = ReviewRow("1", "xml", "info.xml", "Title", source="inferred", candidates=("标题",), image="icon")
    failed = ReviewRow("2", "plugin", "A.esp", "A", source="failed")
    dialog = _show(layout_app, own_window, ReviewReport((row, failed), images={"icon": b"invalid"}))
    assert "没有可用" in dialog.editor.preview.text()
    QTest.keyClick(dialog.entries, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert dialog.decisions == (row.decide("use", "标题"),)
    assert dialog.editor.original.toPlainText() == "A"
    assert "打包时将保留原文" in dialog.hint.text()
    assert "AI" in dialog.retry.text()
    dialog.retry.click()
    assert dialog.retry_failed and not dialog.save_personal


def test_read_only_history_empty_and_personal_actions(layout_app, own_window):
    empty = _show(layout_app, own_window, ReviewReport())
    assert empty.model.rowCount() == 0
    assert empty.editor.actions.isHidden()
    row = ReviewRow("a", "plugin", "a.esp", "Health", "生命", source="manual")
    report = ReviewReport((row,), status="published")
    history = _show(layout_app, own_window, report, read_only=True)
    assert history.editor.text.isReadOnly() and history.editor.actions.isHidden()
    assert history.continue_button.isHidden() and history.personal.isHidden()
    active = _show(layout_app, own_window, report)
    active.personal.click()
    assert active.save_personal and not active.retry_failed


def test_analysis_with_no_output_still_shows_the_result(layout_app, own_window):
    row = ReviewRow("a", "plugin", "a.esp", "Health", "生命", source="manual")
    report = ReviewReport((row,), status="analysis")
    dialog = _show(layout_app, own_window, report, can_continue=False)
    requests = []
    dialog.output_requested.connect(lambda: requests.append(True))
    assert dialog.continue_button.text() == "选择保存位置"
    assert dialog.editor.text.toPlainText() == "生命"
    dialog.editor.text.setPlainText("生命值")
    dialog.continue_button.click()
    assert requests == [True] and dialog.isVisible()
    dialog.set_can_continue(True)
    assert dialog.decisions == (row.decide("use", "生命值"),)
    dialog.continue_button.click()
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_invalid_xml_edit_cannot_publish_after_selection_changes(layout_app, own_window):
    a = ReviewRow("1", "xml", "info.xml", "Use A.esp", source="inferred", candidates=("使用 A.esp",))
    b = ReviewRow("2", "plugin", "A.esp", "A", source="inferred", candidates=("武器",))
    failed = ReviewRow("3", "plugin", "B.esp", "B", source="failed")
    dialog = _show(layout_app, own_window, ReviewReport((a, b, failed)))
    dialog.filter.setCurrentText("核对旧译")
    assert dialog.model.rowCount() == 2
    dialog.kind.setCurrentText("安装界面")
    assert dialog.model.rowCount() == 1
    dialog.editor.text.setPlainText("使用 B.esp")
    assert "格式有误" in dialog.hint.text()
    dialog.kind.setCurrentText("插件")
    assert dialog.editor.original.toPlainText() == "A"
    assert not dialog.continue_button.isEnabled() and not dialog.retry.isEnabled()
    assert dialog.find_invalid.isVisible()
    dialog.find_invalid.click()
    assert dialog.editor.text.toPlainText() == "使用 B.esp"
    dialog.editor.revert.click()
    assert dialog.continue_button.isEnabled() and dialog.retry.isEnabled()
    dialog.editor.translate.click()
    assert dialog.continue_button.isEnabled() and not dialog.retry.isEnabled()


def test_open_from_summary_and_return_without_losing_edits(layout_app, own_window):
    rows = (
        ReviewRow("1", "plugin", "A.esp", "Steel", source="changed", candidates=("铁",), previous_original="Iron"),
        ReviewRow("2", "plugin", "A.esp", "Blade", "剑", source="manual"),
        ReviewRow("3", "pair", "A.esp", "A.esp", "B.esp", source="manual", candidates=("B.esp",)),
    )
    host = own_window(QStackedWidget())
    dialog = ReviewDialog(ReviewReport(rows, notices=("缺少图片",)), host, initial_filter="changed")
    dialog.setWindowFlags(Qt.WindowType.Widget)
    host.addWidget(dialog)
    host.show()
    settle_layout(layout_app)
    assert dialog.model.rowCount() == 1
    assert dialog.editor.previous.toPlainText() == "Iron" and dialog.editor.original.toPlainText() == "Steel"
    assert "铁" in dialog.model.index(0, 3).data()
    dialog.editor.text.setPlainText("钢")
    dialog.back_button.click()
    dialog.set_can_continue(True)
    dialog.apply_filter("manual")
    dialog.show()
    settle_layout(layout_app)
    assert dialog.model.rowCount() == 1 and dialog.model.item(0) == rows[1]
    dialog.apply_filter("pair")
    assert dialog.model.rowCount() == 1 and dialog.model.item(0) == rows[2]
    dialog.apply_filter("files")
    assert dialog.tabs.currentIndex() == 2
    dialog.apply_filter("notices")
    assert dialog.tabs.currentIndex() == 3
    dialog.apply_filter("changed")
    assert dialog.editor.text.toPlainText() == "钢"


def test_preview_shows_translated_names_and_updates_matching_description(layout_app, own_window):
    def item(key, context, original, translation):
        return ReviewRow(key, "xml", "module.xml", original, translation, source="manual", context=context)

    rows = (
        item("step", "Color > 安装步骤", "Color", "颜色"),
        item("group", "Color > Metal > 选项组", "Metal", "材质"),
        item("first", "Color > Metal > Red > 选项名称", "Red", "红色"),
        item("first_detail", "Color > Metal > Red > 选项描述", "Berry", "莓红"),
        item("second", "Color > Metal > Red > 选项名称", "Red", "深红"),
        item("second_detail", "Color > Metal > Red > 选项描述", "Ruby", "宝石红"),
    )
    dialog = _show(layout_app, own_window, ReviewReport(rows))
    dialog.tabs.setCurrentIndex(1)
    dialog.tree.select_key("first")
    assert dialog.tree.topLevelItem(0).text(0) == "颜色"
    assert dialog.installer.title.text() == "红色"
    assert dialog.installer.description.text() == "莓红"
    dialog.installer.edit_description.click()
    assert dialog.editor.text.hasFocus()
    dialog.editor.text.setPlainText("樱桃红")
    assert dialog.installer.description.text() == "樱桃红"
    assert dialog.decisions == (rows[3].decide("use", "樱桃红"),)
    dialog.tree.select_key("second")
    assert dialog.installer.description.text() == "宝石红"
    dialog.installer.edit_name.click()
    assert dialog.editor.text.toPlainText() == "深红"


def test_ai_off_cannot_queue_or_retry_an_ai_call(layout_app, own_window):
    row = ReviewRow("a", "plugin", "a.esp", "Health", source="failed")
    dialog = _show(layout_app, own_window, ReviewReport((row,)), ai_enabled=False)
    assert not dialog.editor.translate.isVisible() and not dialog.retry.isVisible()
    dialog.set_ai_enabled(True)
    dialog.editor.translate.click()
    assert dialog.decisions == (row.decide("translate"),)
    dialog.set_ai_enabled(False)
    assert not dialog.decisions
    assert not dialog.editor.translate.isVisible() and not dialog.retry.isVisible()


@pytest.mark.parametrize("size", [9, 14])
def test_review_filters_share_themed_arrows_and_fit_their_labels(layout_app, own_window, size):
    rows = (
        ReviewRow("a", "plugin", "Weapons.esp", "Sword", source="conflict", candidates=("剑", "长剑")),
        ReviewRow("b", "xml", "ModuleConfig.xml", "Color", context="Color > 安装步骤"),
    )
    dialog = _show(layout_app, own_window, ReviewReport(rows))
    apply_layout_font(dialog, _snapshot(ThemeScheme.LIGHT, 1), size)
    dialog.resize(1080, 720)
    settle_layout(layout_app)
    for combo in (dialog.filter, dialog.kind, dialog.editor.candidates):
        assert combo.isVisible() and combo.property("tbCustomArrow")
        option = QStyleOptionComboBox()
        combo.initStyleOption(option)
        rect = combo.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxEditField, combo
        )
        assert rect.width() - 4 >= option.fontMetrics.horizontalAdvance(combo.currentText())
