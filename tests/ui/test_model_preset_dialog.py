"""Model preset edits, connection checks and the surrounding settings draft."""

from dataclasses import replace
import threading
import time

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QLineEdit, QMessageBox
import pytest

from tests.config.preset_support import preset_repository
from tests.ui.responsive_layout_support import themed_layout_app as themed_layout_app
from tests.ui.test_ui_settings_dialog import _dialog, _preferences
from transbridge.config.llm import LLMConfig
from transbridge.config.model_presets import ModelPreset, ModelPresetStore
from transbridge.ui.settings import connection_checks
from transbridge.ui.settings.model_preset_dialog import ModelPresetDialog
from transbridge.ui.settings.sections import SettingsSection
from transbridge.ui.tools.ai_translator.config_presenter import ConnectionTestResult
from transbridge.ui.worker_registry import get_api_worker_registry


def _settle(app):
    deadline = time.monotonic() + 5
    app.processEvents()
    while get_api_worker_registry().busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()
    assert not get_api_worker_registry().busy


def _edit(dialog, label, address, model, key):
    dialog.name_edit.setText(label)
    dialog.base_url_edit.setText(address)
    dialog.account_edit.setText("review")
    dialog.key_edit.setText(key)
    dialog.model_edit.setText(model)


def test_settings_edits_reopen_and_explicit_tests_use_the_correct_service(layout_app, tmp_path, monkeypatch, caplog):
    repo = preset_repository(tmp_path)
    environment = {"TRANSBRIDGE_LLM_API_KEY": "synthetic-global"}
    expected = {"https://a.example": "synthetic-A", "https://b.example": "synthetic-updated-B"}
    calls = []

    def check(config):
        calls.append((
            config.model,
            config.api_key == expected[config.base_url],
            threading.current_thread() is not threading.main_thread(),
        ))
        return ConnectionTestResult("info", "成功", "synthetic-echo")

    def load():
        return LLMConfig.load_from_file(repository=repo, environment=environment)

    monkeypatch.setattr(connection_checks, "check_llm_connection", check)
    config = load()
    config.model = "single"
    config.save_to_file()
    service, settings = _dialog(
        layout_app,
        _preferences(tmp_path),
        llm_config=load(),
        reload_llm=load,
        initial_section=SettingsSection.AI_SERVICE,
    )
    try:
        settings.show()
        page = settings._settings_pages[SettingsSection.AI_SERVICE]
        assert not page.api_key_edit.isEnabled()
        page.presets_button.click()
        _settle(layout_app)
        dialog = page.findChild(ModelPresetDialog)
        assert dialog.isVisible() and dialog.key_edit.isEnabled()
        assert dialog.key_edit.echoMode() == QLineEdit.EchoMode.Password
        assert not dialog.delete_button.isEnabled() and dialog.default.isChecked()
        _edit(dialog, "快速", "https://a.example", "one", "synthetic-A")
        dialog.allow_subtasks.setChecked(True)
        dialog.save_button.click()
        _settle(layout_app)
        assert "已保存" in dialog.status.text()
        assert dialog.key_edit.text() == ""
        dialog.picker.setFocus()
        QTest.keyClick(dialog.picker, Qt.Key.Key_Down)
        assert not dialog.default.isChecked() and dialog.name_edit.text() == ""
        _edit(dialog, "精校", "https://b.example", "two", "synthetic-B")
        dialog.save_button.click()
        _settle(layout_app)
        dialog.key_edit.setText("synthetic-updated-B")
        dialog.save_button.click()
        _settle(layout_app)
        assert not calls
        dialog.name_edit.setText("未保存")
        dialog.close_button.click()
        _settle(layout_app)
        page.model_edit.setText("edited-single")
        assert settings.apply_draft(), settings.last_notice
        assert load().model == "edited-single"
        store = load().model_preset_store()
        assert [p.name for p in store.catalog().choices] == ["快速", "精校"]
        dialog = ModelPresetDialog(store)
        dialog.show()
        _settle(layout_app)
        for index in (0, 1):
            dialog.picker.setCurrentIndex(index)
            dialog.test_button.click()
            _settle(layout_app)
            assert dialog.test_status.property("tbStatusId") == "success"
            assert "synthetic-" not in dialog.test_status.text()
        assert calls == [("one", True, True), ("two", True, True)]
        dialog.key_edit.setText("synthetic-unsaved")
        dialog.base_url_edit.setText("https://third.example")
        assert dialog.key_edit.text() == ""
        dialog.test_button.click()
        _settle(layout_app)
        assert "密钥" in dialog.test_status.text()
        assert len(calls) == 2
        dialog.reject()
        assert "synthetic-" not in caplog.text
        environment.clear()
        assert [store.resolve(c.preset_id, c.revision).api_key for c in store.catalog().choices] == list(
            expected.values()
        )
    finally:
        settings.reject()
        service.close()


@pytest.mark.parametrize("width", [380, 520])
def test_narrow_form_disable_delete_and_discard(layout_app, tmp_path, monkeypatch, own_window, width):
    repo = preset_repository(tmp_path)
    store = ModelPresetStore(repo)
    source = ModelPreset(name="快速", model="one", base_url="https://a.example", account="review")
    preset = store.save(source, api_key="synthetic-A", expected_revision=0, default=True)
    store.save(replace(source, name="精校", model="two"), expected_revision=1)
    dialog = own_window(ModelPresetDialog(store))
    dialog.resize(width, 420)
    dialog.show()
    _settle(layout_app)
    assert dialog.width() == width
    assert dialog.scroll.horizontalScrollBar().maximum() == 0
    assert dialog.scroll.verticalScrollBar().maximum() > 0
    assert dialog.picker.accessibleName() and dialog.status.accessibleDescription()
    assert dialog.name_edit.text() == "快速"
    dialog.name_edit.setText("精校")
    dialog.save_button.click()
    _settle(layout_app)
    assert "名称" in dialog.status.text()
    assert store.load().revision == 2
    dialog.name_edit.setText("快速")
    dialog.default.setChecked(False)
    dialog.enabled.setChecked(False)
    dialog.save_button.click()
    _settle(layout_app)
    assert store.load().default_id == "" and not store.load().get(preset.preset_id).enabled
    assert "已停用" in dialog.picker.currentText()
    dialog.enabled.setChecked(True)
    dialog.default.setChecked(True)
    dialog.save_button.click()
    _settle(layout_app)
    assert store.load().default_id == preset.preset_id
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    dialog.delete_button.click()
    assert store.load().default_id == preset.preset_id
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    dialog.delete_button.click()
    _settle(layout_app)
    assert store.load().default_id == "" and len(store.catalog().choices) == 1
    dialog.reject()


def test_write_failure_keeps_unsaved_editor_and_prior_key(layout_app, tmp_path, own_window):
    repo = preset_repository(tmp_path)
    store = ModelPresetStore(repo)
    dialog = own_window(ModelPresetDialog(store))
    dialog.show()
    _settle(layout_app)
    _edit(dialog, "快速", "https://a.example", "one", "synthetic-A")
    repo.credential_store.fail_write = True
    dialog.save_button.click()
    _settle(layout_app)
    assert "无法保存" in dialog.status.text() and dialog.save_button.isEnabled()
    assert not store.load().presets
    assert dialog.name_edit.text() == "快速"
    assert dialog.key_edit.text() == "synthetic-A"
    dialog.reject()
