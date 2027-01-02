"""Desktop drafts only use saved APIs. Historical Codex tasks retain their own execution context."""

from __future__ import annotations

from types import SimpleNamespace

from PyQt6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QWidget
import pytest

from tests.ui.fixtures.theme import snapshot as _snapshot
from tests.ui.responsive_layout_support import apply_layout_font, settle_layout, themed_layout_app as themed_layout_app
from tests.ui.tools.ai_read_projection_support import wait_for
from transbridge.application.translation.ai_execution_profile import ensure_workflow_profiles
from transbridge.application.translation.custom_workflow_profile import CustomWorkflowProfile
from transbridge.application.translation.task_config_snapshot import execution_signature, execution_snapshot
from transbridge.config.ai_workflow_profiles import AiWorkflowProfileRepository
from transbridge.config.llm import LLMConfig, workflow_config
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.infra import codex_app_server
from transbridge.ui.foundation.model import ThemeScheme
from transbridge.ui.projection_types import CollectionSlot
from transbridge.ui.settings.draft import SettingsConfigDraft
from transbridge.ui.shell.tool_windows import ToolWindows
from transbridge.ui.tools.ai_translator import custom_profile_presenter
from transbridge.ui.tools.ai_translator.ai_translator_window import AITranslatorWindow
from transbridge.ui.tools.ai_translator.run_request_preparation import prepare_run_request
from transbridge.ui.tools.ai_translator.task_launch import LaunchError
from transbridge.ui.tools.ai_translator.task_runtime import register_launch
from transbridge.ui.workbench.widget import WorkbenchWidget
from transbridge.ui.worker_registry import get_api_worker_registry


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def make_window(app, monkeypatch, tmp_path):
    repo = AiWorkflowProfileRepository(tmp_path / "profiles.json")
    monkeypatch.setattr(custom_profile_presenter, "AiWorkflowProfileRepository", lambda: repo)
    collection = TranslationEntryCollection([
        TranslationEntry("one", "one", "Sample", "", 0, "NPC_:FULL"),
        TranslationEntry("two", "two", "Open the window.", "打开窗户。", 1, "BOOK:DESC"),
    ])
    slot = CollectionSlot("Test", collection, esp_path="Test.esp")
    ctx = SimpleNamespace(
        slots={"test": slot},
        active_slot=slot,
        collection=collection,
        esp_path=slot.esp_path,
        current_project=None,
        label_library={},
        entry_labels={},
    )
    workbench = SimpleNamespace(filtered_entries=lambda: tuple(collection), locate_entry=lambda _: None)
    windows, parents = [], []
    monkeypatch.setattr(codex_app_server, "list_models", lambda **_: pytest.fail("Tasks must not enumerate models"))

    def create(config=None, *, parent=None, profile=None, settings=None, show=True):
        config = config or LLMConfig()
        if profile is not None:
            repo.upsert(profile, select=True)
        monkeypatch.setattr(LLMConfig, "load_from_file", lambda: config)
        window = AITranslatorWindow(ctx, workbench, parent=parent, settings_requested=settings)
        windows.append(window)
        if parent is not None:
            parents.append(parent)
        if show:
            window.show()
            settle_layout(app)
        return window

    yield create
    for window in windows:
        window.close()
        window.deleteLater()
    wait_for(lambda: not get_api_worker_registry().busy)


def test_desktop_has_no_agent_selector_or_implicit_codex_fallback(make_window):
    requested = []
    window = make_window(settings=lambda: requested.append("settings"))
    controls = window._view.controls
    wait_for(lambda: "API Key" in controls.preflight_label.full_text)
    assert not controls.start_btn.isEnabled()
    label = controls.service_summary_label
    assert "Codex" not in label.full_text
    assert label.isVisible() and controls.settings_btn.isVisible()
    assert not label.parentWidget().findChildren(QComboBox)
    assert not label.parentWidget().findChildren(QCheckBox)
    assert not controls.provider_combo.isVisible() and not controls.model_edit.isVisible()
    controls.settings_btn.click()
    assert requested == ["settings"]
    assert window._config_presenter.build().provider == "openai_compatible"


def test_main_menu_save_refreshes_all_drafts_without_erasing_task_edits(make_window, monkeypatch):
    class Bench(QWidget):
        refresh_ai_drafts = WorkbenchWidget.refresh_ai_drafts

    bench = Bench()
    settings = LLMConfig(provider="anthropic", api_key="private", model="api-model", base_url="https://test.invalid")
    host = SimpleNamespace(
        ui_foundation=SimpleNamespace(theme=None, config=None, registry=None, locale=None),
        workbench=bench,
    )
    tools = ToolWindows(host)
    first = make_window(settings, parent=bench, settings=lambda: tools.show_ui_settings("ai_service"))
    second = make_window(settings, parent=bench)
    second._view.controls.mode_polish.click()
    controls = first._view.controls
    controls.concurrent_spin.setValue(9)
    controls.tokens_spin.setValue(1550)
    selections = iter(("first-update", "second-update", "api-model"))
    monkeypatch.setattr(LLMConfig, "save_to_file", lambda self: None)

    class Dialog:
        def __init__(self, *args, llm_config, on_llm_saved, **kwargs):
            self.draft = SettingsConfigDraft(llm_config, on_llm_saved=on_llm_saved)

        def exec(self):
            self.draft.llm.model = next(selections)
            assert self.draft.save().saved
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr("transbridge.ui.settings_dialog.SettingsDialog", Dialog)
    tools.show_ui_settings("ai_service")
    draft = first._config_presenter.build()
    assert (draft.provider, draft.model, draft.max_concurrent) == ("anthropic", "first-update", 9)
    assert draft.api_key == "private" and draft.base_url == "https://test.invalid"
    assert "private" not in str(execution_snapshot(draft))
    wait_for(lambda: "first-update" in controls.service_summary_label.full_text)
    assert "private" not in controls.service_summary_label.toolTip()
    assert second._config_presenter.build().model == "first-update"
    assert controls.concurrent_spin.value() == 9
    assert first._config_presenter.build().max_tokens_per_batch == 1550

    controls.settings_btn.click()
    other = second._view.controls
    for mode in (other.mode_mixed, other.mode_custom, other.mode_translate):
        mode.click()
        draft = second._config_presenter.build()
        assert (draft.provider, draft.model) == ("anthropic", "second-update")
        assert draft.api_key == "private"
    assert first._config_presenter.build().model == "second-update"
    controls.settings_btn.click()
    wait_for(controls.start_btn.isEnabled)
    api = first._config_presenter.build()
    assert (api.provider, api.model, api.api_key) == ("anthropic", "api-model", "private")
    assert api.base_url == "https://test.invalid" and api.max_concurrent == 9
    assert "Anthropic · api-model" in controls.service_summary_label.full_text
    assert settings.model == "api-model" and settings.max_concurrent == 100
    bench.close()


def test_unsaved_or_failed_settings_do_not_change_service(make_window, monkeypatch):
    window = make_window(LLMConfig(model="api", api_key="private"))
    draft = SettingsConfigDraft(LLMConfig(), on_llm_saved=window.refresh_service)
    draft.llm.model = "new-model"
    assert window._config_presenter.build().provider == "openai_compatible"

    def fail_save(self):
        raise OSError("test failure")

    monkeypatch.setattr(LLMConfig, "save_to_file", fail_save)
    assert not draft.save().saved
    assert window._config_presenter.build().provider == "openai_compatible"


def test_refresh_failure_does_not_report_persistence_failure(monkeypatch, caplog):
    def fail_refresh(config):
        raise RuntimeError("test refresh failure")

    monkeypatch.setattr(LLMConfig, "save_to_file", lambda self: None)
    draft = SettingsConfigDraft(LLMConfig(model="saved", api_key="private"), on_llm_saved=fail_refresh)
    assert draft.save().saved
    assert "AI settings saved but open task drafts could not refresh" in caplog.text


@pytest.mark.parametrize("fail", [False, True])
def test_service_refresh_waits_for_launch_to_return_to_draft(make_window, monkeypatch, fail):
    bench = QWidget()
    window = make_window(LLMConfig(model="api", api_key="private"), parent=bench)
    config = LLMConfig(model="new-model", api_key="private")
    launch = register_launch(window)
    WorkbenchWidget.refresh_ai_drafts(bench, config)
    assert window._config_presenter.build().provider == "openai_compatible"
    if fail:
        monkeypatch.setattr("PyQt6.QtWidgets.QMessageBox.warning", lambda *args: None)
        launch._failed(LaunchError("test task", "test startup failure"))
    else:
        launch.cancel()
    wait_for(window._view.controls.start_btn.isEnabled)
    assert window._config_presenter.build().model == "new-model"
    window.close()
    WorkbenchWidget.refresh_ai_drafts(bench, LLMConfig(model="other"))
    assert "new-model" in window._view.controls.service_summary_label.full_text
    bench.close()


@pytest.mark.parametrize("base_mode", ["translate", "polish", "mixed"])
def test_custom_workflow_keeps_profile_limits_and_api_service(make_window, base_mode):
    config = LLMConfig(model="api-model")
    profile = CustomWorkflowProfile.from_config("Custom", base_mode, LLMConfig(max_concurrent=11))
    window = make_window(config, profile=profile)
    controls = window._view.controls
    controls.mode_custom.click()
    assert window._view_port.mode == base_mode
    presenter = window._config_presenter
    assert presenter.profile_config().max_concurrent == 11
    assert presenter.active_custom_profile.limits["max_concurrent"] == 11
    wait_for(lambda: "API Key" in controls.preflight_label.full_text)
    assert not controls.start_btn.isEnabled()
    api = presenter.build()
    assert (api.model, api.max_concurrent) == ("api-model", 11)
    assert config.provider == "openai_compatible"


def test_custom_task_continuation_keeps_captured_settings_without_applying_base_preset(make_window):
    config = LLMConfig(api_key="private", model="api")
    profile = CustomWorkflowProfile.from_config("Custom", "polish", LLMConfig(pp_strategy="strict"))
    window = make_window(config, profile=profile)
    window._view.controls.mode_custom.click()
    wait_for(window._view.controls.start_btn.isEnabled)
    snapshot = execution_snapshot(window._config_presenter.build())
    assert snapshot["pp_strategy"] == "strict"
    reopened = make_window(config, show=False)
    reopened._view.controls.mode_polish.click()
    presenter = reopened._config_presenter
    presenter.restore_task_config(snapshot, "polish")
    presenter.refresh_service(LLMConfig(model="api", api_key="private"))
    assert execution_snapshot(presenter.build()) == snapshot


def test_rules_only_polish_can_start_and_continue_without_codex_model(make_window):
    config = LLMConfig()
    profiles = ensure_workflow_profiles(config)
    for mode in ("polish", "mixed"):
        profiles[mode].update(
            pp_strategy="strict",
            pp_enable_quality_gate=False,
            pp_enable_refinement=False,
            pp_enable_polish=False,
            pp_enable_arbitration=False,
        )
    window = make_window(config)
    controls = window._view.controls
    controls.mode_mixed.click()
    wait_for(lambda: "API Key" in controls.preflight_label.full_text)
    assert not controls.start_btn.isEnabled()
    controls.mode_polish.click()
    wait_for(controls.start_btn.isEnabled)
    draft = workflow_config(window._config_presenter.build(), agent="codex")
    assert (draft.provider, draft.model) == ("codex", "")
    snapshot = execution_snapshot(draft)
    reopened = make_window(config, show=False)
    reopened._view.controls.mode_polish.click()
    presenter = reopened._config_presenter
    presenter.restore_task_config(snapshot, "polish")
    reopened.show()
    wait_for(reopened._view.controls.start_btn.isEnabled)
    assert "Codex" in reopened._view.controls.service_summary_label.full_text
    assert execution_snapshot(presenter.build()) == snapshot


def test_continue_api_task_uses_original_api_model_and_keeps_current_key(make_window):
    window = make_window(LLMConfig(api_key="current", model="api"))
    controls = window._view.controls
    controls.mode_polish.click()
    presenter = window._config_presenter
    saved = presenter.profile_config()
    saved.api_key, saved.model = "previous", "original-api-model"
    restored = presenter.restore_task_config(execution_snapshot(saved), "polish")
    window.refresh_service(LLMConfig(model="later-model", api_key="private"))
    assert "OpenAI 兼容 · original-api-model" in controls.service_summary_label.full_text
    for config in (restored, presenter.build()):
        assert (config.model, config.api_key) == ("original-api-model", "current")
        assert execution_signature(config) == execution_signature(saved)


def test_prepared_run_caps_the_shared_budget_and_detaches_api_settings():
    original = LLMConfig(provider="codex", model="selected", api_key="private", base_url="https://test.invalid")
    entry = TranslationEntry("one", "one", "Sample", "", 0, "NPC_:FULL")
    request = prepare_run_request("test", "translate", original, [entry]).execution_request()
    assert request.request_budget.max_in_flight == request.config.max_concurrent == 2
    assert not request.config.api_key and not request.config.base_url
    assert original.max_concurrent == 100 and original.api_key == "private"
    original.model = "other"
    assert request.config.model == "selected"


def test_run_identity_ignores_saved_workflow_default_but_keeps_effective_model():
    fields = dict(provider="openai_compatible", model="selected", max_concurrent=2)
    entry = TranslationEntry("one", "one", "Sample", "", 0, "NPC_:FULL")

    def digest(**overrides):
        config = SimpleNamespace(**(fields | overrides))
        return prepare_run_request("test", "translate", config, [entry]).spec.config_digest

    legacy = digest()
    assert legacy == digest(workflow_codex_model="new-default")
    assert legacy != digest(model="other")


@pytest.mark.parametrize("mode", ["translate", "polish", "mixed"])
def test_continue_codex_uses_agent_defaults_without_rewriting_api_controls(make_window, mode):
    window = make_window(LLMConfig(api_key="private", model="api-model"), show=False)
    getattr(window._view.controls, f"mode_{mode}").click()
    presenter = window._config_presenter
    config = presenter.build()
    config.provider, config.model, config.api_key, config.base_url = "codex", "", "", ""
    config.max_concurrent = 2
    snapshot = execution_snapshot(config)
    restored = presenter.restore_task_config(snapshot, mode)
    window.show()
    draft = presenter.build()
    assert execution_snapshot(draft) == snapshot
    assert execution_signature(draft) == execution_signature(config)
    assert draft.model == "" and not draft.api_key and not draft.base_url and not restored.api_key
    assert window._view.controls.model_edit.text() == "api-model"
    assert window._view.controls.apikey_edit.text() == "private"
    window.refresh_service(LLMConfig(model="later-model", api_key="private"))
    assert "Codex 自行选择模型" in window._view.controls.service_summary_label.full_text
    # Old records keep their identity only for the existing continuation check.
    old = {**snapshot, "provider": "codex", "model": "historical-model"}
    legacy = presenter.restore_task_config(old, mode)
    assert execution_signature(legacy) == execution_signature(old)
    assert presenter.build().model == "historical-model"  # For the original task signature only.


@pytest.mark.parametrize("scheme", [ThemeScheme.LIGHT, ThemeScheme.DARK])
def test_long_model_elides_without_displacing_settings_at_large_text(layout_app, make_window, scheme):
    model = "test-" + "long-name-" * 24
    window = make_window(LLMConfig(model=model, api_key="private"))
    apply_layout_font(window, _snapshot(scheme, 1), 14)
    window.resize(720, 560)
    settle_layout(layout_app)
    controls = window._view.controls
    label = controls.service_summary_label
    assert window.width() == 720 and controls.settings_btn.isVisible()
    assert label.geometry().right() < controls.settings_btn.geometry().left()
    assert label.text() != label.full_text
    assert model in label.full_text and label.full_text == label.toolTip() == label.accessibleDescription()
