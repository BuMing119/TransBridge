"""Use the live settings widgets to compare a draft theme with the active application."""

from types import SimpleNamespace

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QAbstractSpinBox, QComboBox, QLineEdit, QPushButton

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from tests.ui.test_ui_settings_dialog import _dialog, _preferences
from transbridge.config.llm import LLMConfig
from transbridge.config.task_results import TaskResultPreferenceRepository
from transbridge.config.ui_preferences import ThemeMode
from transbridge.ui.foundation.theme_service import ThemePreference
from transbridge.ui.settings.sections import SettingsSection


def _interior(widget):
    image = widget.grab().toImage()
    return image.pixelColor(round(6 * image.devicePixelRatio()), image.height() // 2)


def test_preview_paints_candidate_skin_without_changing_live_controls_or_focus(layout_app, tmp_path):
    service, dialog = _dialog(layout_app, _preferences(tmp_path))
    try:
        service.set_preference(ThemePreference(ThemeMode.LIGHT), persist=False)
        dialog.show()
        dialog.activateWindow()
        preview = dialog.preview
        primary = next(b for b in preview.findChildren(QPushButton) if b.property("tbSemanticState") == "primary")
        disabled = next(b for b in preview.findChildren(QPushButton) if not b.isEnabled())
        preview._input.setFocus()
        preview._input.setText("预览草稿")
        preview._input.selectAll()
        dialog._scroll.ensureWidgetVisible(preview._input)
        settle_layout(layout_app)
        active = service.snapshot().palette
        for mode in (ThemeMode.DARK, ThemeMode.LIGHT):
            dialog.set_draft(ThemePreference(mode))
            settle_layout(layout_app)
            candidate = preview.snapshot.palette
            assert _interior(primary) == candidate.link().color()
            assert _interior(disabled) == candidate.button().color()
            assert _interior(dialog._apply_button) == active.link().color()
            assert layout_app.palette().base().color() == active.base().color()
            assert preview._input.selectedText() == "预览草稿" and preview._input.hasFocus()
            assert preview._table.parent().objectName() == "tbTableSurface"
            assert not preview._table.showGrid() and preview._table.verticalHeader().isHidden()
        QTest.keyClick(preview._input, Qt.Key.Key_Tab)
        assert primary.hasFocus()
    finally:
        dialog.reject()
        dialog.deleteLater()
        service.close()


def test_settings_editors_and_environment_credentials_keep_their_roles(layout_app, tmp_path):
    preferences = _preferences(tmp_path)
    source = LLMConfig()
    source._environment = {"TRANSBRIDGE_EMBEDDING_API_KEY": "test-environment-value"}
    source.embedding.local_model_id = "local-model"
    service, dialog = _dialog(
        layout_app,
        preferences,
        task_result_preferences=TaskResultPreferenceRepository(preferences._repository),
        llm_config=source,
        paratranz_config=SimpleNamespace(
            credential_configured=False, token="", base_url="https://example.invalid", timeout=30
        ),
    )
    try:
        dialog.resize(720, 480)
        dialog.show()
        for section in SettingsSection:
            page = dialog._settings_pages[section]
            for field in page.findChildren((QComboBox, QAbstractSpinBox, QLineEdit)):
                if isinstance(field, QLineEdit) and isinstance(field.parentWidget(), QAbstractSpinBox):
                    continue
                assert field.property("tbComponentKind") == "input", (section, field)
        dialog.select_section(SettingsSection.EMBEDDING)
        embedding = dialog._settings_pages[SettingsSection.EMBEDDING]
        for mode in ("api", "disabled", "local", "api"):
            embedding.mode_combo.setCurrentIndex(embedding.mode_combo.findData(mode))
            assert embedding.api_key_edit.isReadOnly() and not embedding.api_key_edit.isEnabled()
            assert not embedding.api_key_edit.text()
        embedding.mode_combo.setCurrentIndex(embedding.mode_combo.findData("local"))
        for mode in (ThemeMode.DARK, ThemeMode.LIGHT):
            service.set_preference(ThemePreference(mode), persist=False)
            settle_layout(layout_app)
            field = embedding.local_model_edit
            assert field.isReadOnly() and field.property("tbReadOnlyField")
            field.setFocus()
            field.selectAll()
            QTest.keyClick(field, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
            assert layout_app.clipboard().text() == "local-model"
            field.deselect()
            image = field.grab().toImage()
            assert (
                image.pixelColor(image.width() - 6, image.height() // 2)
                == service.snapshot().palette.midlight().color()
            )
    finally:
        dialog.reject()
        dialog.deleteLater()
        service.close()
