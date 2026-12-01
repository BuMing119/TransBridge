from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QPushButton

from tests.ui.test_file_desk_integration import _open_plugin, desk_window as desk_window_fixture
from transbridge.ui.workbench.translation_import_dialog import TranslationImportDialog

desk_window = desk_window_fixture


def test_reference_selection_follows_the_file_between_desktop_modes(desk_window, tmp_path, monkeypatch):
    window = desk_window
    _open_plugin(window, tmp_path, monkeypatch)
    reference = tmp_path / "donor.json"
    reference.write_text("[]", encoding="utf-8")

    monkeypatch.setattr("transbridge.ui.shell.file_desk_actions.run_migration", lambda *_, on_finished=None, **__: None)
    original_exec = TranslationImportDialog.exec

    def choose_in_import_dialog(dialog):
        dialog.source_input.setText(str(reference))
        dialog.format_combo.setCurrentIndex(dialog.format_combo.findData("json.dsd"))
        QTimer.singleShot(0, dialog.import_button.click)
        return original_exec(dialog)

    monkeypatch.setattr(TranslationImportDialog, "exec", choose_in_import_dialog)
    window.findChild(QPushButton, "fileDesk_import").click()

    window.findChild(QPushButton, "shellStandardMode").click()
    dialog = window.parse_coordinator.apply_migration()
    assert dialog.source_input.text() == str(reference)
    assert dialog.format_combo.currentData() == "json.dsd"
    dialog.reject()

    replacement = tmp_path / "another.xml"
    dialog = window.parse_coordinator.apply_migration(str(replacement), "xt", "xml.xt")
    assert dialog.source_input.text() == str(replacement)
    dialog.reject()
    window.findChild(QPushButton, "shellSimpleMode").click()
    assert reference.name in window._file_desk.view._import_card._detail_label.text()

    window.findChild(QPushButton, "shellStandardMode").click()
    monkeypatch.setattr(window.parse_coordinator, "_run_migrate", lambda *_: None)
    window.parse_coordinator.apply_migration(str(replacement), "xt", "xml.xt").accept()
    window.findChild(QPushButton, "shellSimpleMode").click()
    assert replacement.name in window._file_desk.view._import_card._detail_label.text()
