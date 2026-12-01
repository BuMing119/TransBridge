"""Publish through the file desk, its real SQLite source, and the normal export window."""

import json

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QFileDialog, QPushButton
import pytest

from tests.contracts.io.test_open_translation_file import source_file
from tests.ui.operations.test_export_json_dialog import _finish_export
from tests.ui.test_file_desk_integration import desk_window as desk_window_fixture
from tests.ui.test_project_creation_reuse import _until
from transbridge.ui.operations.write_dialog import WritePlanDialog
from transbridge.ui.workbench.translation_import_dialog import TranslationImportDialog

desk_window = desk_window_fixture


@pytest.mark.parametrize("needs_reference", [False, True], ids=["translated-xml", "plugin-and-reference"])
def test_file_desk_writes_translations_to_paratranz_json(desk_window, tmp_path, monkeypatch, needs_reference):
    window = desk_window
    context = window.context
    xml = source_file(tmp_path, "xml.xt")
    source = tmp_path / "Test.esp" if needs_reference else xml
    original = source.read_bytes()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(source), ""))
    desk = window._file_desk.view
    desk.findChild(QPushButton, "fileDesk_source").click()
    export = desk.findChild(QPushButton, "fileDesk_export")
    _until(lambda: export.isVisible() and export.isEnabled())
    if needs_reference:
        assert [e.translation for e in context.collection] == [""]
        original_exec = TranslationImportDialog.exec

        def accept_reference(dialog):
            dialog.source_input.setText(str(xml))
            QTimer.singleShot(0, dialog.import_button.click)
            return original_exec(dialog)

        monkeypatch.setattr(TranslationImportDialog, "exec", accept_reference)

    export.click()
    _until(lambda: window.findChild(WritePlanDialog) is not None)
    dialog = window.findChild(WritePlanDialog)
    try:
        output = tmp_path / "file-desk-export.json"
        formats = dialog._field_edits["output_format"]
        formats.setCurrentIndex(formats.findData("json.paratranz"))
        assert formats.currentData() == "json.paratranz"
        dialog._field_edits["target_path"].setText(str(output))
        dialog._confirm_button.click()
        _finish_export(dialog, QApplication.instance())
        (exported,) = json.loads(output.read_text(encoding="utf-8"))
        assert (exported["original"], exported["translation"]) == ("Hello", "你好")
        assert [entry.translation for entry in context.collection] == ["你好"]
        assert window.project_commands.save(window.runtime_context).is_success
        restored = window.current_project_opener.prepare_active(window.runtime_context)
        assert restored.is_success, restored.diagnostics
        (hydration,) = restored.value.hydrations
        assert [entry.translation for entry in hydration.entries] == ["你好"]
        assert source.read_bytes() == original
    finally:
        dialog.close()
