"""The settings page only manages API endpoints. Opening it never starts an agent."""

from types import SimpleNamespace

import pytest

from tests.ui.responsive_layout_support import apply_layout_font, settle_layout, themed_layout_app as themed_layout_app
from tests.ui.test_ui_settings_dialog import _dialog, _preferences
from tests.ui.tools.ai_read_projection_support import wait_for
from transbridge.config.llm import LLMConfig
from transbridge.config.ui_preferences import ThemeMode
from transbridge.infra import codex_app_server
from transbridge.ui.foundation.theme_service import ThemePreference
from transbridge.ui.settings.sections import SettingsSection
from transbridge.ui.worker_registry import get_api_worker_registry


@pytest.fixture
def settings(layout_app, tmp_path, monkeypatch):
    pairs = []
    saved = []
    monkeypatch.setattr(LLMConfig, "save_to_file", lambda config: saved.append(config.copy_for_execution()))
    monkeypatch.setattr(codex_app_server, "list_models", lambda **_: pytest.fail("unexpected Codex discovery"))

    def show(*, section="ai_service", locale=None, api_key="private", url="https://test.invalid"):
        config = LLMConfig(
            provider="anthropic",
            api_key=api_key,
            base_url=url,
            model="api-model",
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
def test_only_api_services_can_be_saved(settings, key):
    ui = settings(api_key=key)
    page = ui.page
    combo = page.provider_combo
    assert [combo.itemData(i) for i in range(combo.count())] == ["openai_compatible", "anthropic"]
    assert not hasattr(page, "codex_models") and not hasattr(page, "refresh_button")
    for field in (page.model_edit, page.api_key_edit, page.base_url_edit, page.test_button):
        assert field.isVisible()
    page.model_edit.setText("updated")
    assert ui.dialog.apply_draft()
    assert (ui.saved[0].model, ui.saved[0].api_key) == ("updated", key)
    assert ui.original.model == "api-model"


def test_api_validation_still_applies(settings):
    ui = settings(url="invalid-url")
    assert not ui.dialog.apply_draft() and not ui.saved


def test_api_picker_fits_narrow_settings_with_large_font(settings, layout_app):
    locale = SimpleNamespace(gettext=lambda source: source, snapshot=SimpleNamespace(active_locale="en-US"))
    ui = settings(locale=locale)
    ui.dialog.resize(720, 480)
    page = ui.page
    assert page.provider_combo.accessibleName() == "Provider"
    for mode in (ThemeMode.LIGHT, ThemeMode.DARK):
        ui.service.set_preference(ThemePreference(mode), persist=False)
        apply_layout_font(ui.dialog, ui.service.snapshot(), 14)
        settle_layout(layout_app)
        assert ui.dialog._stack.currentWidget().horizontalScrollBar().maximum() == 0
        assert page.provider_combo.geometry().bottom() < page.model_edit.geometry().top()
        assert page.model_edit.geometry().bottom() < page.concurrent_spin.geometry().top()
