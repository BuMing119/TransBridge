from __future__ import annotations

from pathlib import Path
from threading import Event
from types import SimpleNamespace

from PyQt6.QtWidgets import QApplication, QGroupBox, QLineEdit, QMessageBox
import pytest

from tests.contracts.io.test_translation_import_policy import target_and_source
from tests.plugin_fixtures import write_plugin
from tests.ui.test_project_creation_reuse import _until
from transbridge.application.contracts import RequestContext
from transbridge.config.dictionary_preferences import DictionaryPreferences
from transbridge.config.repository import ConfigRepository
from transbridge.config.text_encoding import TextEncodings
from transbridge.config.ui_preferences import UiPreferenceRepository
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.translation_memory.library import DictionaryLibrary
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.theme_service import ThemeService
from transbridge.ui.settings import dictionary_page as dictionary_page_module
from transbridge.ui.settings.dictionary_import_dialog import MainLibraryImportDialog
from transbridge.ui.settings.dictionary_page import DictionarySettingsPage
from transbridge.ui.settings.sections import SECTION_LABELS, SettingsSection
from transbridge.ui.settings_dialog import SettingsDialog
from transbridge.ui.shell.dictionary_events import dictionary_events


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def _app_context(tmp_path: Path):
    repo = ConfigRepository(tmp_path / "config.ini", legacy_path=tmp_path / "legacy")
    prefs = DictionaryPreferences(repo)
    return SimpleNamespace(
        dictionary_preferences=prefs,
        dictionary_base_dir=tmp_path / "dictionary",
        game_profile="skyrimse",
        text_encoding_defaults=SimpleNamespace(load=TextEncodings),
    )


def test_section_labels_split_terminology_and_dictionary():
    labels = dict(SECTION_LABELS)
    assert labels[SettingsSection.TERMINOLOGY] == "术语库"
    assert labels[SettingsSection.DICTIONARY] == "翻译词典"
    assert SettingsSection.parse("dictionary") is SettingsSection.DICTIONARY
    assert SettingsSection.parse("terms") is SettingsSection.TERMINOLOGY


def test_settings_dialog_persists_dictionary_toggles_and_notifies_events(qapp, tmp_path: Path):
    ctx = _app_context(tmp_path)
    registry = create_builtin_registry()
    ui_prefs = UiPreferenceRepository(ConfigRepository(tmp_path / "ui.ini", legacy_path=tmp_path / "legacy-ui"))
    theme = ThemeService(qapp, registry, ui_prefs)
    theme.start()
    events_seen = []
    dictionary_events().preferences_changed.connect(lambda: events_seen.append(True))
    dialog = SettingsDialog(
        theme,
        ui_prefs,
        registry=registry,
        initial_section=SettingsSection.DICTIONARY,
        app_context=ctx,
    )
    try:
        assert dialog.current_section is SettingsSection.DICTIONARY
        page = dialog._settings_pages[SettingsSection.DICTIONARY]
        assert isinstance(page, DictionarySettingsPage)
        _until(lambda: page._worker is None)
        assert page.save_on_save_check.isChecked()
        assert page.apply_on_open_check.isChecked()

        page.save_on_save_check.setChecked(False)
        assert page.dirty
        assert dialog._apply_button.isEnabled()
        assert dialog.apply_draft()
        assert not ctx.dictionary_preferences.save_on_project_save
        assert ctx.dictionary_preferences.apply_on_plugin_open
        assert events_seen
    finally:
        dialog.close()
        theme.close()


def test_dictionary_settings_page_manages_main_libraries_async(qapp, tmp_path: Path, monkeypatch):
    ctx = _app_context(tmp_path)
    lib = DictionaryLibrary(ctx.dictionary_base_dir)
    lib.save([TranslationEntry("k1", "k1", "Hello", "你好", 1, None)], "BaseMod", main="Alpha", create_main=True)
    lib.save([TranslationEntry("k2", "k2", "World", "世界", 1, None)], "BaseMod", main="Beta", create_main=True)
    lib.select_main("Alpha")

    page = DictionarySettingsPage(ctx)
    page.show()
    assert isinstance(page.storage_label, QLineEdit)
    assert page.storage_label.isReadOnly()
    assert not page.findChildren(QGroupBox)
    assert page.delete_btn.property("tbSemanticState") == "error"
    try:
        _until(lambda: page._worker is None and page.mains_table.rowCount() == 2)
        assert page.mains_table.item(0, 0).text() == "Alpha"
        assert page.mains_table.item(0, 2).text() == "已启用"

        page.mains_table.selectRow(1)
        page._activate_selected_main()
        _until(lambda: page._worker is None and lib.active_main() == "Beta")
        assert page.mains_table.item(1, 2).text() == "已启用"

        page._deactivate_main()
        _until(lambda: page._worker is None and lib.active_main() == "")

        page.mains_table.selectRow(0)
        monkeypatch.setattr(QMessageBox, "question", lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes)
        page._delete_selected_main()
        _until(lambda: page._worker is None and page.mains_table.rowCount() == 1)
        assert lib.list_mains() == ["Beta"]
    finally:
        page.dispose()
        page.close()


@pytest.mark.parametrize("mode", ["create", "append"])
def test_main_import_binds_project_encoding_and_strings_language(qapp, tmp_path, mode):
    ctx = _app_context(tmp_path)
    ctx.runtime_context = RequestContext("test", project_id="project", variant_id="variant")
    project = TextEncodings(source_language="japanese", target_language="french", input_encoding="cp932")
    ctx.project_text_encodings = SimpleNamespace(active_encodings=lambda request: project)
    plugin = write_plugin(tmp_path / "Sample.esp", [(0x800, "Greeting", "Hello")])
    dialog = MainLibraryImportDialog(ctx, mode=mode, target_main="Demo")
    try:
        dialog.source_edit.setText(str(plugin))
        dialog.pair_mode_combo.setCurrentIndex(dialog.pair_mode_combo.findData("strings-directory"))
        dialog.pair_path_edit.setText(str(tmp_path))
        assert dialog.strings_lang_edit.text() == "french"
        ctx.project_text_encodings.active_encodings = lambda request: TextEncodings()
        request = dialog._build_request()
        assert (request.source_locale, request.target_locale) == ("ja", "fr")
        assert (request.source_language, request.input_encoding) == ("japanese", project.input_encoding)
        dialog.strings_lang_edit.setText("german")
        assert dialog._build_request().strings_lang == "german"
        dialog.strings_lang_edit.clear()
        assert dialog._build_request().strings_lang == "french"
    finally:
        dialog.close()


def test_main_import_without_project_uses_global_read_settings(qapp, tmp_path):
    ctx = _app_context(tmp_path)
    defaults = TextEncodings(source_language="japanese", target_language="german", input_encoding="cp932")
    ctx.text_encoding_defaults.load = lambda: defaults
    _, xml_path = target_and_source(tmp_path, "xml.eet")
    dialog = MainLibraryImportDialog(ctx, mode="create", target_main="Demo")
    try:
        dialog.source_edit.setText(str(xml_path))
        request = dialog._build_request()
        assert (request.source_locale, request.target_locale) == ("ja", "de")
        assert request.input_encoding == defaults.input_encoding
        assert request.strings_lang == "german"
    finally:
        dialog.close()


def test_main_library_import_dialog_requires_pair_for_plugin_and_imports_bilingual(qapp, tmp_path: Path):
    ctx = _app_context(tmp_path)
    esp = write_plugin(tmp_path / "Solo.esp", [(0x800, "Greeting", "Hello")])
    dialog = MainLibraryImportDialog(ctx, mode="create", base_dir=ctx.dictionary_base_dir)
    try:
        dialog.name_edit.setText("SoloLib")
        dialog.source_edit.setText(str(esp))
        assert "必须选择配对的译文来源" in dialog.pair_hint_label.text()
        assert not dialog.import_btn.isEnabled()
        dialog._start_import()
        assert dialog._worker is None
        assert "必须指定配对译文来源" in dialog.status_label.text()

        _target, xml_path = target_and_source(tmp_path, "xml.eet")
        dialog.source_edit.setText(str(xml_path))
        index = dialog.pair_mode_combo.findData("none")
        dialog.pair_mode_combo.setCurrentIndex(index)
        assert dialog.import_btn.isEnabled()
        dialog.activate_check.setChecked(True)
        dialog._start_import()
        _until(lambda: dialog._worker is None)
        assert dialog.result_data is not None, dialog.status_label.text()
        assert dialog.result_data.main_name == "SoloLib"
        assert dialog.result_data.imported_count == 1
        assert DictionaryLibrary(ctx.dictionary_base_dir).active_main() == "SoloLib"
    finally:
        dialog.close()


def test_scope_switch_during_slow_load_discards_stale_results_and_deletes_current_scope(
    qapp, tmp_path: Path, monkeypatch
):
    class _Signal:
        def __init__(self) -> None:
            self._slots = []

        def connect(self, slot) -> None:
            self._slots.append(slot)

        def disconnect(self, slot) -> None:
            self._slots.remove(slot)

        def emit(self) -> None:
            for slot in list(self._slots):
                slot()

    repo = ConfigRepository(tmp_path / "config.ini", legacy_path=tmp_path / "legacy")
    encodings = TextEncodings(target_language="chinese")
    ctx = SimpleNamespace(
        dictionary_preferences=DictionaryPreferences(repo),
        dictionary_base_dir=tmp_path / "dictionary",
        game_profile="skyrimse",
        text_encoding_defaults=SimpleNamespace(load=lambda: encodings),
        text_encodings_changed=_Signal(),
    )
    zh_lib = DictionaryLibrary(ctx.dictionary_base_dir, target_locale="zh")
    fr_lib = DictionaryLibrary(ctx.dictionary_base_dir, target_locale="fr")
    zh_lib.save([], "Mod", main="Shared", create_main=True)
    fr_lib.save([TranslationEntry("k1", "k1", "Bonjour", "你好", 1, None)], "Mod", main="Shared", create_main=True)

    zh_started, zh_release, zh_done = Event(), Event(), Event()
    real_read = dictionary_page_module._read_summaries

    def slow_zh_read(library):
        if library.target_locale == "zh":
            zh_started.set()
            assert zh_release.wait(5)
            try:
                return real_read(library)
            finally:
                zh_done.set()
        return real_read(library)

    monkeypatch.setattr(dictionary_page_module, "_read_summaries", slow_zh_read)
    page = DictionarySettingsPage(ctx)
    page.show()
    try:
        assert zh_started.wait(5)
        assert not page.delete_btn.isEnabled()

        encodings = TextEncodings(target_language="french")
        ctx.text_encodings_changed.emit()
        assert page.mains_table.rowCount() == 0
        assert not page.delete_btn.isEnabled()
        assert not page.create_import_btn.isEnabled()

        zh_release.set()
        assert zh_done.wait(5)
        _until(lambda: page._worker is None and not page._pending_refresh and page.mains_table.rowCount() == 1)
        assert page.mains_table.item(0, 0).text() == "Shared"
        assert page.mains_table.item(0, 1).text() == "1"

        page.mains_table.selectRow(0)
        assert page.delete_btn.isEnabled()

        prompts = []

        def confirm(_parent, _title, text, _buttons, _default):
            prompts.append(text)
            return QMessageBox.StandardButton.Yes

        monkeypatch.setattr(QMessageBox, "question", confirm)
        page._delete_selected_main()
        _until(lambda: page._worker is None and page.mains_table.rowCount() == 0)

        assert prompts and "共 1 条译文" in prompts[0]
        assert zh_lib.list_mains() == ["Shared"]
        assert fr_lib.list_mains() == []
    finally:
        zh_release.set()
        page.dispose()
        page.close()


def test_append_dialog_writes_to_partition_selected_before_language_change(qapp, tmp_path, monkeypatch):
    ctx = _app_context(tmp_path)
    zh = DictionaryLibrary(ctx.dictionary_base_dir, target_locale="zh")
    fr = DictionaryLibrary(ctx.dictionary_base_dir, target_locale="fr")
    for lib in (zh, fr):
        lib.save([], "Mod", main="Shared", create_main=True)
    _, xml_path = target_and_source(tmp_path, "xml.eet")

    def submit_after_language_change(dialog):
        assert "en → zh" in dialog.name_label.text()
        ctx.text_encoding_defaults.load = lambda: TextEncodings(target_language="french")
        page._on_scope_changed()
        dialog.source_edit.setText(str(xml_path))
        dialog.import_btn.click()
        _until(lambda: dialog._worker is None)
        return dialog.result()

    monkeypatch.setattr(MainLibraryImportDialog, "exec", submit_after_language_change)
    page = DictionarySettingsPage(ctx)
    page.show()
    try:
        _until(lambda: page._worker is None and page.mains_table.rowCount() == 1)
        page.mains_table.selectRow(0)
        page._append_selected_main()
        _until(lambda: page._worker is None and not page._pending_refresh)
        assert zh.list_main_summaries()[0].record_count == 1
        assert fr.list_main_summaries()[0].record_count == 0
    finally:
        page.dispose()
        page.close()


def test_dictionary_error_is_shown_inline_only_when_settings_page_is_visible(qapp, tmp_path, monkeypatch):
    from transbridge.translation_memory.library import UnsupportedDictionaryFormatError

    ctx = _app_context(tmp_path)
    registry = create_builtin_registry()
    prefs = UiPreferenceRepository(ConfigRepository(tmp_path / "ui.ini", legacy_path=tmp_path / "legacy-ui"))
    theme = ThemeService(qapp, registry, prefs)
    theme.start()
    started, release = Event(), Event()
    warnings = []

    def delayed_failure(_library):
        started.set()
        assert release.wait(5)
        raise UnsupportedDictionaryFormatError("synthetic details")

    monkeypatch.setattr(dictionary_page_module, "_read_summaries", delayed_failure)
    monkeypatch.setattr(
        QMessageBox, "warning", lambda parent, title, _text: warnings.append((parent.isVisible(), title))
    )
    dialog = SettingsDialog(
        theme, prefs, registry=registry, initial_section=SettingsSection.APPEARANCE, app_context=ctx
    )
    try:
        dialog.show()
        page = dialog._settings_pages[SettingsSection.DICTIONARY]
        assert page._worker is None and not started.is_set()
        assert not warnings
        dialog.select_section(SettingsSection.DICTIONARY)
        assert started.wait(5)
        dialog.select_section(SettingsSection.APPEARANCE)
        release.set()
        _until(lambda: page._worker is None)
        assert not warnings
        assert "不支持的词典文件" in page.main_status_label.text()
        dialog.select_section(SettingsSection.DICTIONARY)
        _until(page.main_status_label.isVisible)
        assert "synthetic" not in page.main_status_label.text()
        assert not warnings
    finally:
        release.set()
        dialog.close()
        theme.close()
