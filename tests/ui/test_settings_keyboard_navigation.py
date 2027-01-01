from __future__ import annotations

from types import SimpleNamespace

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app  # noqa: F401
from tests.ui.test_ui_settings_dialog import _dialog, _preferences
from transbridge.config.dictionary_preferences import DictionaryPreferences
from transbridge.config.llm import LLMConfig
from transbridge.config.repository import ConfigRepository
from transbridge.config.task_results import TaskResultPreferenceRepository
from transbridge.config.text_encoding import TextEncodings
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.ui.foundation.theme_service import ThemePreference
from transbridge.ui.settings.sections import SettingsSection


def test_missing_optional_pages_do_not_leave_empty_sections_or_broken_links(layout_app, tmp_path):
    service, dialog = _dialog(layout_app, _preferences(tmp_path), initial_section="ai_service")
    try:
        dialog.show()
        settle_layout(layout_app)
        assert not dialog._api_button.isVisible()
        assert dialog.current_section is SettingsSection.APPEARANCE
        expected = [SettingsSection.APPEARANCE, SettingsSection.TEXT_ENCODING, SettingsSection.STORAGE]
        assert dialog._stack.count() == dialog._section_list.count() == len(expected)
        for index, section in enumerate(expected):
            dialog._section_list.setCurrentRow(index)
            assert dialog.current_section is section
            page = dialog._settings_pages[section]
            assert page.isVisible()
        dialog.select_section("paratranz")
        assert dialog.current_section is SettingsSection.STORAGE
    finally:
        dialog.reject()
        service.close()


@pytest.mark.parametrize("mode", [ThemeMode.LIGHT, ThemeMode.DARK])
def test_settings_tab_visits_active_form_before_footer_and_returns_to_navigation(layout_app, tmp_path, mode):
    preferences = _preferences(tmp_path)
    dict_repo = ConfigRepository(tmp_path / "dictionary.ini", legacy_path=tmp_path / "dictionary-legacy")
    app_context = SimpleNamespace(
        dictionary_preferences=DictionaryPreferences(dict_repo),
        dictionary_base_dir=tmp_path / "dictionaries",
        game_profile="skyrimse",
        text_encoding_defaults=SimpleNamespace(load=TextEncodings),
    )
    service, dialog = _dialog(
        layout_app,
        preferences,
        task_result_preferences=TaskResultPreferenceRepository(preferences._repository),
        llm_config=LLMConfig(),
        paratranz_config=SimpleNamespace(
            credential_configured=False, token="", base_url="https://example.invalid", timeout=30
        ),
        app_context=app_context,
    )
    try:
        service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False)
        dialog.resize(720, 480)
        dialog.show()
        dialog.activateWindow()
        for section in SettingsSection:
            dialog.select_section(section)
            navigation = dialog._section_list
            navigation.setFocus()
            settle_layout(layout_app)
            page = dialog._stack.currentWidget()
            visited = []
            for _ in range(60):
                QTest.keyClick(layout_app.focusWidget(), Qt.Key.Key_Tab)
                focused = layout_app.focusWidget()
                if focused is navigation:
                    break
                visited.append(focused)
            else:
                pytest.fail(f"Tab cannot leave {section.value}")

            assert visited and page.isAncestorOf(visited[0]), section.value
            assert visited[-2:] == [dialog._apply_button, dialog._cancel_button], section.value
            footer_reached = False
            for focused in visited:
                if focused in (dialog._default_button, dialog._apply_button, dialog._cancel_button):
                    footer_reached = True
                elif footer_reached:
                    pytest.fail(f"Tab returns to form after footer in {section.value}")
                else:
                    assert page.isAncestorOf(focused), section.value

            for expected in reversed(visited):
                QTest.keyClick(layout_app.focusWidget(), Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
                assert layout_app.focusWidget() is expected, section.value
            QTest.keyClick(layout_app.focusWidget(), Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
            assert layout_app.focusWidget() is navigation
    finally:
        dialog.reject()
        dialog.deleteLater()
        service.close()
