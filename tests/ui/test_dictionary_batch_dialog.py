# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offscreen desktop tests for the personal dictionary collection workflow."""

from threading import get_ident
from types import SimpleNamespace

from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PyQt6.QtGui import QDragEnterEvent, QDropEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QMenu
import pytest

from tests.plugin_fixtures import write_plugin
from tests.ui.test_project_creation_reuse import _until
from transbridge.application.projects.dictionary_batch import BatchResult
from transbridge.config.text_encoding import TextEncodings
from transbridge.translation_memory.library import DictionaryLibrary
from transbridge.ui.dictionary_batch import BatchDictionaryDialog, dialog as ui


@pytest.fixture
def dialog(tmp_path, request):
    context = SimpleNamespace(
        dictionary_base_dir=tmp_path / "db",
        text_encoding_defaults=SimpleNamespace(load=TextEncodings),
    )
    window = BatchDictionaryDialog(context)
    window.show()

    def close():
        window.close()
        _until(lambda: window._worker is None)
        window.close()

    request.addfinalizer(close)
    return window


def _plugins(root, name="Sample"):
    original, translation = root / "orig", root / "translated"
    original.mkdir(exist_ok=True)
    translation.mkdir(exist_ok=True)
    return (
        write_plugin(original / f"{name}.esp", [(0x800, "Sword", "Sword"), (0x801, "Fire", "Fire")]),
        write_plugin(translation / f"{name}.esp", [(0x800, "Sword", "剑")]),
    )


def _settle(dialog):
    _until(lambda: dialog._worker is None)


def _choose(button, name):
    next(action for action in button.menu().actions() if action.text() == name).trigger()


def _browse_cell(dialog, column):
    cell = dialog.table.visualRect(dialog.model.index(0, column))
    button = dialog.file_cells.button_rect(cell)
    QTest.mouseClick(dialog.table.viewport(), Qt.MouseButton.LeftButton, pos=button.center())
    QApplication.processEvents()


def test_directory_scan_personal_library_statistics_and_overwrite(dialog, tmp_path, monkeypatch):
    plugin, translation = _plugins(tmp_path)
    assert dialog.target_label.text() == "个人库　·　Skyrim SE　·　英语 → 中文"
    assert dialog.empty.isVisible() and not dialog.details.isVisible()
    assert dialog.keep.isChecked() and dialog.table.isColumnHidden(4)
    assert not dialog.save.isEnabled() and not dialog.overwrite.isChecked()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(plugin.parent))
    _choose(dialog.add_plugins, "选择文件夹…")
    _settle(dialog)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: ([str(translation)] * 2, ""))
    _choose(dialog.add_translations, "已汉化插件…")
    _settle(dialog)
    model = dialog.model
    assert model.rowCount() == 1
    assert model.pair_at(0).plugin == plugin
    assert model.selected() and dialog.save.isEnabled()
    assert not dialog.empty.isVisible() and not dialog.details.isVisible()
    dialog.table.setCurrentIndex(model.index(0, 0))
    QTest.keyClick(dialog.table, Qt.Key.Key_Space)
    assert not dialog.save.isEnabled()
    QTest.keyClick(dialog.table, Qt.Key.Key_Space)
    dialog.save.click()
    _settle(dialog)
    library = DictionaryLibrary(tmp_path / "db")
    assert dialog.changed, dialog.details.toPlainText()
    assert list(library.library_entries()) == [("Sword", "剑", "", "Sample")]
    assert "新增 1" in dialog.status.text()
    assert model.index(0, 4).data() == "1 / 2"
    assert not dialog.table.isColumnHidden(4) and dialog.details.isVisible()
    assert "未匹配 1" in dialog.details.toPlainText()
    assert not dialog.save.isEnabled()

    write_plugin(translation, [(0x800, "Sword", "宝剑")])
    for overwrite in (False, True):
        model.setData(model.index(0, 0), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
        (dialog.overwrite if overwrite else dialog.keep).click()
        dialog.save.click()
        _settle(dialog)
        assert ("更新 1" if overwrite else "保留已有译文 1") in dialog.status.text()
        assert list(library.library_entries())[0][1] == ("宝剑" if overwrite else "剑")
    dialog.table.selectRow(0)
    dialog.remove.click()
    assert model.rowCount() == 0 and not dialog.save.isEnabled()
    dialog.clear.click()
    assert not dialog.clear.isEnabled()
    assert dialog.empty.isVisible() and dialog.table.isColumnHidden(4)
    assert dialog.changed


def test_drop_and_manual_pair_edit_survive_rescan(dialog, tmp_path, monkeypatch):
    plugin, _ = _plugins(tmp_path)
    source = tmp_path / "Export.xml"
    source.write_text("<DocumentElement><ESP><ORIGINAL>Sword</ORIGINAL></ESP></DocumentElement>", encoding="utf-8")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path)) for path in (plugin, source)])
    args = Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    drag = QDragEnterEvent(QPoint(2, 2), *args)
    QApplication.sendEvent(dialog, drag)
    assert drag.isAccepted()
    drop = QDropEvent(QPointF(2, 2), *args)
    QApplication.sendEvent(dialog, drop)
    assert drop.isAccepted()
    _settle(dialog)
    model = dialog.model
    assert model.rowCount() == 1
    assert not model.selected()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(plugin), ""))
    dialog.table.setCurrentIndex(model.index(0, 0))
    QTest.keyClick(dialog.table, Qt.Key.Key_Return)
    assert model.selected()[0].plugin == plugin
    dialog.rescan.click()
    _settle(dialog)
    assert model.selected()[0].plugin == plugin
    replacement = tmp_path / "Other.xml"
    replacement.write_bytes(source.read_bytes())
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(replacement), ""))
    dialog.table.activated.emit(model.index(0, 1))
    _settle(dialog)
    assert model.pair_at(0).translation == replacement
    assert model.pair_at(0).plugin is None and not model.selected()


def test_declared_plugin_is_a_hint_until_the_user_supplies_the_original(dialog, tmp_path, monkeypatch):
    plugin, _ = _plugins(tmp_path)
    xml = tmp_path / "Export.xml"
    xml.write_text("<SSTXMLRessources><Params><Addon>Sample.esp</Addon></Params></SSTXMLRessources>")
    dialog._scan(translations=(xml,))
    _settle(dialog)
    model = dialog.model
    assert model.index(0, 0).data() == "Sample.esp"
    assert model.index(0, 3).data() == "缺少原文"
    assert dialog.details.isVisible()
    assert not model.selected() and not dialog.save.isEnabled()
    dialog._scan(plugins=(plugin,))
    _settle(dialog)
    assert model.selected()[0].plugin == plugin
    replacement = tmp_path / "OtherExport.xml"
    replacement.write_text("<SSTXMLRessources><Params><Addon>Other.esp</Addon></Params></SSTXMLRessources>")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(replacement), ""))
    _browse_cell(dialog, 1)
    _settle(dialog)
    assert model.index(0, 0).data() == "Other.esp"
    assert not model.selected()


def test_retry_selected_failures_keeps_completed_results(dialog, tmp_path):
    plugin, translation = _plugins(tmp_path)
    missing, other = _plugins(tmp_path, "Broken")
    dialog._scan(plugins=(plugin, missing), translations=(translation, other))
    _settle(dialog)
    missing.unlink()
    dialog.save.click()
    _settle(dialog)
    assert dialog.changed and dialog.retry.isVisible()
    assert dialog.model.index(1, 3).data() == "失败"
    _plugins(tmp_path, "Broken")
    dialog.retry.click()
    _settle(dialog)
    assert "新增 1" in dialog.status.text() and "无变化 0" in dialog.status.text()
    assert not dialog.retry.isVisible()
    assert [dialog.model.index(i, 5).data() for i in range(2)] == ["1", "1"]


def test_cancellation_waits_for_worker_and_keeps_committed_results(dialog, tmp_path, monkeypatch):
    plugin, translation = _plugins(tmp_path)
    second, other = _plugins(tmp_path, "Second")
    dialog._scan(plugins=(plugin, second), translations=(translation, other))
    _settle(dialog)
    gui_thread = get_ident()

    def delayed(target, pairs, *, cancellation, progress, **kwargs):
        assert get_ident() != gui_thread
        progress(2, 2, pairs[1].translation)
        assert cancellation.wait(5)
        return BatchResult(pairs[0], "success", total=1, matched=1, inserted=1), BatchResult(pairs[1], "cancelled")

    monkeypatch.setattr(ui, "run_batch", delayed)
    dialog.save.click()
    _until(lambda: "Second.esp" in dialog.status.text())
    assert not dialog.save.isEnabled() and not dialog.tools.isEnabled()
    dialog.close()
    _settle(dialog)
    assert dialog.changed and dialog.isVisible()
    assert "已取消" in dialog.status.text() and "新增 1" in dialog.status.text()
    assert dialog.model.selected() == (dialog.model.pair_at(1),)
    dialog.close_btn.click()
    assert not dialog.isVisible()


def test_multiple_plugins_can_be_chosen_by_path_in_the_table(dialog, tmp_path):
    plugin, translation = _plugins(tmp_path)
    duplicate = tmp_path / "duplicate" / plugin.name
    duplicate.parent.mkdir()
    duplicate.write_bytes(plugin.read_bytes())
    dialog._scan(plugins=(plugin, duplicate), translations=(translation,))
    _settle(dialog)
    assert dialog.model.index(0, 3).data() == "多个匹配"
    assert not dialog.save.isEnabled()
    _browse_cell(dialog, 0)
    menu = QApplication.activePopupWidget()
    assert isinstance(menu, QMenu)
    next(action for action in menu.actions() if action.text() == str(duplicate)).trigger()
    menu.close()
    assert dialog.model.selected()[0].plugin == duplicate
    assert dialog.save.isEnabled() and not dialog.details.isVisible()


def test_strings_choice_keeps_folder_as_one_row_across_rescan(dialog, tmp_path, monkeypatch):
    folder = tmp_path / "翻译"
    folder.mkdir()
    (folder / "extra.xml").write_text("<DocumentElement/>")
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(folder))
    _choose(dialog.add_translations, "Strings 文件夹…")
    _settle(dialog)
    dialog.rescan.click()
    _settle(dialog)
    assert dialog.model.translations() == (folder,)
    assert dialog.model.index(0, 2).data() == "Strings 文件夹"


def test_bad_translation_shows_readable_error_without_parser_details(dialog, tmp_path, monkeypatch):
    bad = tmp_path / "bad.xml"
    bad.write_text("<DocumentElement><ESP></DocumentElement>")
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: ([str(bad)], ""))
    _choose(dialog.add_translations, "翻译文件…")
    _settle(dialog)
    assert dialog.model.index(0, 3).data() in {"无法读取", "格式不支持"}
    assert "mismatched tag" not in dialog.details.toPlainText()
    assert not dialog.save.isEnabled()
