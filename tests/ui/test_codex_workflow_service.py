"""One provider dropdown, with different model and credential fields for Codex."""

from threading import Event, get_ident
from types import SimpleNamespace

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
import pytest

from tests.ui.responsive_layout_support import apply_layout_font, settle_layout, themed_layout_app as themed_layout_app
from tests.ui.test_ui_settings_dialog import _dialog, _preferences
from tests.ui.tools.ai_read_projection_support import wait_for
from transbridge.config.llm import CODEX_MAX_CONCURRENT, LLMConfig, workflow_config
from transbridge.config.ui_preferences import ThemeMode
from transbridge.infra.codex_app_server import CodexModel
from transbridge.ui.foundation.theme_service import ThemePreference
from transbridge.ui.settings import codex_model_combo, connection_checks
from transbridge.ui.settings.sections import SettingsSection
from transbridge.ui.worker_registry import get_api_worker_registry


def _models(_stop):
    return (
        CodexModel("alternative", False, ("low", "none"), "low"),
        CodexModel("default", True, ("low", "medium"), "medium"),
    )


@pytest.fixture
def settings(layout_app, tmp_path, monkeypatch):
    pairs = []
    saved = []
    monkeypatch.setattr(LLMConfig, "save_to_file", lambda config: saved.append(config.copy_for_execution()))
    monkeypatch.setattr(codex_model_combo, "_read_models", _models)

    def show(model="", *, section="ai_service", locale=None, api_key="private", url="https://test.invalid"):
        config = LLMConfig(
            provider="anthropic",
            api_key=api_key,
            base_url=url,
            model="api-model",
            workflow_codex_model=model,
        )
        service, dialog = _dialog(
            layout_app, _preferences(tmp_path), llm_config=config, initial_section=section, locale_service=locale
        )
        pairs.append((service, dialog))
        page = dialog._settings_pages[SettingsSection.AI_SERVICE]
        dialog.show()
        settle_layout(layout_app)
        return SimpleNamespace(service=service, dialog=dialog, page=page, original=config, saved=saved)

    yield show
    for service, dialog in pairs:
        dialog.reject()
        dialog.deleteLater()
        service.close()
    wait_for(lambda: not get_api_worker_registry().busy)


@pytest.mark.parametrize("key", ["", "private"])
def test_choose_codex_without_overwriting_api_credentials(settings, key):
    ui = settings(api_key=key)
    page = ui.page
    combo = page.provider_combo
    assert [combo.itemText(i) for i in range(combo.count())] == ["OpenAI 兼容", "Anthropic", "Codex (ChatGPT)"]
    assert combo.currentText() == "Anthropic" and page.test_button.text() == "测试 AI 连接"
    assert not hasattr(page, "workflow_service") and not page.codex_models.isVisible()
    QTest.keyClick(combo, Qt.Key.Key_Down)
    wait_for(lambda: page.codex_models.currentText() == "default")
    assert combo.currentData() == "codex" and not page.codex_models.isEditable()
    assert f"单个任务最多并发 {CODEX_MAX_CONCURRENT} 个请求" in page._note.text()
    assert page.concurrent_spin.value() == ui.original.max_concurrent
    for editor in (page.model_edit, page.api_key_edit, page.base_url_edit, page.test_status):
        assert not editor.isVisible() and not page.layout().labelForField(editor).isVisible()
    assert not page.test_button.isVisible() and page.refresh_button.isVisible()
    assert "最低可用档位（low），仍会推理" in page.codex_models.toolTip()
    assert page.codex_models.accessibleDescription() == page.codex_models.toolTip()
    QTest.keyClick(page.codex_models, Qt.Key.Key_Up)
    assert page.codex_models.currentText() == "alternative" and "none" in page.codex_models.toolTip()
    assert ui.dialog.apply_draft()
    (saved,) = ui.saved
    assert saved.workflow_codex_model == "alternative"
    execution = workflow_config(saved)
    assert execution.provider == "codex" and execution.model == "alternative"
    assert not execution.api_key and not execution.base_url
    assert ui.original.workflow_codex_model == ""
    assert (saved.provider, saved.model, saved.api_key, saved.base_url) == (
        "anthropic",
        "api-model",
        key,
        "https://test.invalid",
    )
    assert saved.max_concurrent == ui.original.max_concurrent


def test_unknown_efforts_show_the_declared_default_without_claiming_a_minimum(settings, monkeypatch):
    model = CodexModel("new", True, ("custom", "future"), "future")
    monkeypatch.setattr(codex_model_combo, "_read_models", lambda _: (model,))
    combo = settings("new").page.codex_models
    wait_for(lambda: combo.count() == 1)
    assert "无法确定最低档位" in combo.toolTip()
    assert "默认档位（future）" in combo.toolTip()


def test_saved_model_is_preferred_and_switch_to_api_is_explicit(settings):
    ui = settings("alternative")
    page = ui.page
    wait_for(lambda: page.codex_models.count() == 2)
    assert page.codex and page.codex_models.currentText() == "alternative"
    page.provider_combo.setCurrentIndex(1)
    for editor in (page.model_edit, page.api_key_edit, page.base_url_edit):
        assert editor.isVisible() and page.layout().labelForField(editor).isVisible()
    assert not page.codex_models.isVisible() and not page.refresh_button.isVisible()
    assert page.test_button.isVisible()
    assert ui.dialog.apply_draft()
    assert ui.saved[0].workflow_codex_model == ""
    assert ui.saved[0].model == "api-model" and ui.saved[0].api_key == "private"


def test_codex_refresh_only_reloads_catalog_and_does_not_send_an_api_request(settings, monkeypatch):
    seen = []
    calls = []

    def discover(stop):
        calls.append(True)
        return _models(stop)

    def check(config):
        seen.append((config.provider, config.model))
        return connection_checks.ConnectionTestResult("info", "ok", "connected")

    monkeypatch.setattr(connection_checks, "check_llm_connection", check)
    monkeypatch.setattr(codex_model_combo, "_read_models", discover)
    ui = settings("alternative")
    page = ui.page
    wait_for(lambda: page.codex_models.count() == 2)
    page.codex_models.setCurrentIndex(1)
    page.refresh_button.click()
    wait_for(lambda: page.codex_models.count() == 2)
    assert len(calls) == 2 and page.codex_models.currentText() == "default"
    page.test_button.click()  # Even a programmatic click on a hidden control must never use the API.
    assert not seen and not ui.saved
    page.provider_combo.setCurrentIndex(1)
    page.test_button.click()
    wait_for(lambda: page.test_status.text() == "connected" and page.test_button.isEnabled())
    assert seen == [("anthropic", "api-model")] and not ui.saved
    assert ui.page.test_button.text() == "测试 AI 连接"


def test_switching_back_preserves_pending_api_draft_without_a_codex_write(settings):
    ui = settings()
    page = ui.page
    page.model_edit.setText("pending")
    page.api_key_edit.setText("replacement")
    page.base_url_edit.setText("")
    page.provider_combo.setCurrentIndex(2)
    wait_for(lambda: page.codex_models.count() == 2)
    page.provider_combo.setCurrentIndex(1)
    assert page.model_edit.text() == "pending" and page.api_key_edit.text() == "replacement"
    assert page.base_url_edit.text() == ""
    assert ui.dialog.apply_draft()
    (saved,) = ui.saved
    assert not saved.workflow_codex_model and saved.provider == "anthropic"
    assert (saved.model, saved.api_key, saved.base_url) == ("pending", "replacement", "")


def test_switching_to_codex_never_commits_hidden_api_draft_even_after_failed_save(settings):
    ui = settings()
    page = ui.page
    page.provider_combo.setCurrentIndex(0)
    page.model_edit.setText("pending")
    page.api_key_edit.setText("replacement")
    page.base_url_edit.setText("invalid-url")
    assert not ui.dialog.apply_draft() and "Base URL" in ui.dialog.last_notice
    page.provider_combo.setCurrentIndex(2)
    wait_for(lambda: page.codex_models.count() == 2)
    assert ui.dialog.apply_draft()
    (saved,) = ui.saved
    assert saved.workflow_codex_model == "default" and saved.provider == "anthropic"
    assert (saved.model, saved.api_key, saved.base_url) == ("api-model", "private", "https://test.invalid")


def test_testing_an_api_then_applying_codex_preserves_only_the_previously_saved_api(settings, monkeypatch):
    seen = []

    def check(config):
        seen.append((config.provider, config.api_key, config.model, config.base_url, config.workflow_codex_model))
        return connection_checks.ConnectionTestResult("info", "ok", "connected")

    monkeypatch.setattr(connection_checks, "check_llm_connection", check)
    ui = settings("alternative")
    page = ui.page
    wait_for(lambda: page.codex_models.count() == 2)
    page.provider_combo.setCurrentIndex(0)
    page.model_edit.setText("pending")
    page.api_key_edit.setText("replacement")
    page.base_url_edit.setText("https://pending.invalid")
    page.test_button.click()
    wait_for(lambda: page.test_status.text() == "connected" and page.test_button.isEnabled())
    assert seen == [("openai_compatible", "replacement", "pending", "https://pending.invalid", "")]
    assert ui.dialog._config_draft.llm.api_key == "private"
    page.provider_combo.setCurrentIndex(2)
    wait_for(lambda: page.codex_models.count() == 2)
    assert page.codex_models.currentText() == "alternative"
    assert ui.dialog.apply_draft()
    (saved,) = ui.saved
    assert saved.workflow_codex_model == "alternative" and saved.provider == "anthropic"
    assert (saved.model, saved.api_key, saved.base_url) == ("api-model", "private", "https://test.invalid")


def test_refresh_does_not_replace_user_choice_with_old_saved_model(settings, monkeypatch):
    ui = settings("alternative")
    models = ui.page.codex_models
    wait_for(lambda: models.count() == 2)
    models.setCurrentIndex(1)
    monkeypatch.setattr(codex_model_combo, "_read_models", lambda stop: _models(stop)[:1])
    ui.page.refresh_button.click()
    wait_for(lambda: models.count() == 1)
    assert models.currentIndex() == -1 and not ui.dialog.apply_draft()
    assert not ui.saved
    monkeypatch.setattr(codex_model_combo, "_read_models", _models)
    ui.page.refresh_button.click()
    wait_for(lambda: models.count() == 2)
    assert models.currentText() == "default" and ui.dialog.apply_draft()
    assert ui.saved[0].workflow_codex_model == "default"


def test_broken_dormant_api_does_not_block_codex_but_embedding_is_validated(settings):
    ui = settings(url="invalid-url")
    ui.page.provider_combo.setCurrentIndex(2)
    wait_for(lambda: ui.page.codex_models.count() == 2)
    embedding = ui.dialog._settings_pages[SettingsSection.EMBEDDING]
    embedding.base_url_edit.setText("invalid-embedding")
    assert not ui.dialog.apply_draft() and "Embedding" in ui.dialog.last_notice
    embedding.base_url_edit.clear()
    assert ui.dialog.apply_draft()
    assert ui.saved[0].base_url == "invalid-url" and ui.saved[0].workflow_codex_model == "default"


def test_invalid_saved_codex_model_reports_validation_instead_of_switching_to_api(settings):
    ui = settings("invalid\nmodel", section="appearance")
    assert not ui.dialog.apply_draft()
    assert not ui.saved and "Codex" in ui.dialog.last_notice


@pytest.mark.parametrize("visible", [True, False])
def test_unavailable_saved_model_never_substituted_on_unrelated_save(settings, monkeypatch, visible):
    calls = []

    def discover(stop):
        calls.append(True)
        return _models(stop)

    monkeypatch.setattr(codex_model_combo, "_read_models", discover)
    ui = settings("missing", section="ai_service" if visible else "appearance")
    if visible:
        wait_for(lambda: ui.page.codex_models.count() == 2)
        assert ui.page.codex and ui.page.codex_models.currentIndex() == -1
        assert "不可用" in ui.page.codex_models.placeholderText()
    assert ui.dialog.apply_draft()
    assert ui.saved[0].workflow_codex_model == "missing"
    assert bool(calls) is visible


def test_unavailable_login_preserves_previous_choice_during_unrelated_save(settings, monkeypatch):
    monkeypatch.setattr(codex_model_combo, "_read_models", lambda _: ())
    ui = settings("alternative")
    wait_for(lambda: "登录" in ui.page.codex_models.placeholderText())
    ui.page.concurrent_spin.setValue(7)
    assert ui.dialog.apply_draft()
    (saved,) = ui.saved
    assert saved.max_concurrent == 7 and saved.workflow_codex_model == "alternative"


def test_loading_and_failed_new_selection_prevent_saving_api_by_accident(settings, monkeypatch):
    entered, release = Event(), Event()
    gui_thread = get_ident()

    def discover(stop):
        assert get_ident() != gui_thread
        entered.set()
        assert release.wait(5)
        return ()

    monkeypatch.setattr(codex_model_combo, "_read_models", discover)
    ui = settings()
    ui.page.provider_combo.setCurrentIndex(2)
    wait_for(entered.is_set)
    ui.dialog.select_section("appearance")
    assert not ui.dialog.apply_draft()
    assert ui.dialog.current_section is SettingsSection.AI_SERVICE
    assert not ui.saved and "Codex" in ui.dialog.last_notice
    release.set()
    wait_for(ui.page.refresh_button.isEnabled)
    assert not ui.dialog.apply_draft() and not ui.saved
    monkeypatch.setattr(codex_model_combo, "_read_models", _models)
    ui.page.refresh_button.click()
    wait_for(lambda: ui.page.codex_models.count() == 2)
    assert ui.dialog.apply_draft() and ui.saved[0].workflow_codex_model == "default"


@pytest.mark.parametrize("close", [False, True])
def test_cancel_stops_discovery_and_ignores_late_result(settings, monkeypatch, close):
    entered, stopped = Event(), Event()

    def discover(stop):
        entered.set()
        assert stop.wait(5)
        stopped.set()
        return _models(stop)

    monkeypatch.setattr(codex_model_combo, "_read_models", discover)
    ui = settings("alternative")
    wait_for(entered.is_set)
    if close:
        ui.dialog.reject()
    else:
        ui.page.provider_combo.setCurrentIndex(1)
    wait_for(lambda: stopped.is_set() and not get_api_worker_registry().busy)
    assert not ui.saved and not ui.page.codex_models.count()


def test_codex_picker_fits_narrow_settings_with_large_font(settings, layout_app):
    locale = SimpleNamespace(gettext=lambda source: source, snapshot=SimpleNamespace(active_locale="en-US"))
    ui = settings("alternative", locale=locale)
    ui.dialog.resize(720, 480)
    page = ui.page
    wait_for(lambda: page.codex_models.count() == 2)
    assert page.provider_combo.accessibleName() == "Provider"
    assert "Supports no reasoning (none)" in page.codex_models.toolTip()
    page.codex_models.setCurrentIndex(1)
    assert "lowest supported effort (low)" in page.codex_models.toolTip()
    assert "Reasoning remains enabled." in page.codex_models.accessibleDescription()
    assert f"{CODEX_MAX_CONCURRENT} concurrent calls per task" in page._note.text()
    assert page.refresh_button.text() == "Refresh models"
    for mode in (ThemeMode.LIGHT, ThemeMode.DARK):
        ui.service.set_preference(ThemePreference(mode), persist=False)
        apply_layout_font(ui.dialog, ui.service.snapshot(), 14)
        settle_layout(layout_app)
        assert ui.dialog._stack.currentWidget().horizontalScrollBar().maximum() == 0
        assert page.provider_combo.geometry().bottom() < page.codex_models.geometry().top()
        assert page.codex_models.geometry().bottom() < page.concurrent_spin.geometry().top()
        assert page.codex_models.width() > page.codex_models.fontMetrics().horizontalAdvance("alternative")
