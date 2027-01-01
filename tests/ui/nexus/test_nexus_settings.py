from functools import partial
from threading import Event
from types import SimpleNamespace

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QLineEdit, QPushButton, QScrollArea
import pytest

from tests.contracts.config.test_unified_repository import MemoryStore
from tests.nexus.test_client import KEY, Transport, response
from tests.ui.responsive_layout_support import apply_layout_font, settle_layout
from tests.ui.test_file_desk_integration import _mode, desk_window  # noqa: F401
from tests.ui.test_project_creation_reuse import _until
from tests.ui.test_ui_settings_dialog import _dialog, _preferences
from transbridge.bootstrap.nexus import build_nexus_client
from transbridge.config.nexus import NexusConfig
from transbridge.config.repository import ConfigRepository
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.ui.foundation.theme_service import ThemePreference
from transbridge.ui.settings.draft import NexusSettingsDraft
from transbridge.ui.settings.nexus_page import NexusSettingsPage
from transbridge.ui.settings.sections import SettingsSection


@pytest.fixture
def settings(tmp_path, own_window):
    transport = Transport(response({"user_id": 45, "name": "测试账号"}))
    repository = ConfigRepository(
        tmp_path / "nexus.ini", legacy_path=tmp_path / "legacy", credential_store=MemoryStore()
    )
    config = NexusConfig(repository, client_factory=partial(build_nexus_client, transport=transport))
    app = QApplication.instance()
    service, dialog = _dialog(
        app,
        _preferences(tmp_path),
        nexus_config=config,
        # A nonfunctional ParaTranz configuration must not block a Nexus-only change.
        paratranz_config=SimpleNamespace(credential_configured=False, base_url="", timeout=30),
        initial_section="nexus",
    )
    try:
        own_window(dialog)
        dialog.resize(720, 480)
        dialog.show()
        dialog.activateWindow()
        app.processEvents()
        yield dialog, dialog._settings_pages[SettingsSection.NEXUS], config, transport
    finally:
        dialog.reject()
        service.close()


def test_account_requires_explicit_validation_before_save_and_disconnect(settings):
    dialog, page, config, transport = settings
    assert dialog.current_section is SettingsSection.NEXUS
    assert page.key_edit.echoMode() is QLineEdit.EchoMode.Password
    assert page.isVisible() and not page.test_button.isEnabled() and not transport.calls
    assert page.connection_badge.text() == "未连接"
    assert page.download_edit.placeholderText() == "每次询问"
    assert page.output_edit.placeholderText() == "与第一个文件同目录"
    assert not page.disconnect_check.isVisible() and not page.test_status.isVisible()
    dialog._section_list.setFocus()
    QTest.keyClick(dialog._section_list, Qt.Key.Key_Tab)
    assert page.key_edit.hasFocus()
    page.key_edit.setText(KEY)
    assert not dialog.apply_draft() and "验证" in dialog.last_notice
    QTest.keyClick(page.test_button, Qt.Key.Key_Space)
    _until(lambda: page.test_button.isEnabled())
    assert "测试账号" in page.test_status.text() and config.account is None
    assert "应用" in page.test_status.text() and page.connection_badge.text() == "已验证"
    page.key_edit.setText("different")
    assert not dialog.apply_draft() and "验证" in dialog.last_notice
    transport.results = iter([response({"user_id": 46, "name": "已更换"})])
    page.test_button.click()
    _until(lambda: page.test_button.isEnabled())
    page.output_edit.setText("D:/成品")
    page.format_combo.setCurrentIndex(1)
    page.archive_check.setChecked(True)
    assert dialog.apply_draft()
    assert config.account.account_id == 46 and page.key_edit.text() == ""
    assert page.connection_badge.text() == "已连接" and page.account_label.text() == "已更换"
    assert "46" in page.account_label.toolTip() and page.disconnect_check.isVisible()
    assert config.preferences.archive_format == "7z" and config.preferences.archive_previous
    page.disconnect_check.setChecked(True)
    assert not page.key_edit.isEnabled() and not page.test_button.isEnabled()
    assert "发布记录" in page.test_status.text() and page.connection_badge.text() == "待断开"
    assert dialog.apply_draft() and config.account is None
    assert page.connection_badge.text() == "未连接" and page.key_edit.isVisible()
    assert config.preferences.output_dir == "D:/成品"
    assert len(transport.calls) == 2


def test_invalid_credential_is_never_saved_or_displayed(settings, caplog):
    dialog, page, config, transport = settings
    transport.results = iter([response({"detail": KEY}, status=401)])
    page.key_edit.setText(KEY)
    page.test_button.click()
    _until(lambda: page.test_button.isEnabled())
    assert "401" not in page.test_status.text() and "新密钥" in page.test_status.text()
    assert page.connection_badge.text() == "验证失败"
    assert not dialog.apply_draft() and not config.account
    assert KEY not in page.test_status.text() + dialog.last_notice + caplog.text


@pytest.mark.parametrize("cancel", [True, False])
def test_cancel_or_edit_during_validation_discards_late_result(settings, monkeypatch, cancel):
    dialog, page, config, transport = settings
    release = Event()
    original = transport.request

    def blocked(*args, **kwargs):
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(transport, "request", blocked)
    page.key_edit.setText(KEY)
    page.test_button.click()
    try:
        assert not page.test_button.isEnabled()
        if cancel:
            QTest.keyClick(dialog, Qt.Key.Key_Escape)
            assert dialog.disposed and page.key_edit.text() == ""
        else:
            page.key_edit.setText("new-key")
    finally:
        release.set()
        _until(lambda: page._worker is None)
    assert "测试账号" not in page.test_status.text() and config.account is None
    if not cancel:
        assert not dialog.apply_draft() and "验证" in dialog.last_notice


def test_header_account_menu_reaches_nexus_from_either_mode_without_paratranz(request, monkeypatch):
    window = request.getfixturevalue("desk_window")
    navigation = window.mode_tabs.navigation
    opened = []
    monkeypatch.setattr(window.tool_windows, "show_ui_settings", opened.append)
    for mode in ("Simple", "Standard"):
        _mode(window, mode).click()
        QTest.keyClick(navigation._user_panel, Qt.Key.Key_Space)
        assert navigation._account_menu.isVisible()
        navigation._account_menu.close()
        navigation._nexus_action.trigger()
        navigation._provider_action.trigger()
    assert opened == ["nexus", "paratranz", "nexus", "paratranz"]
    navigation.set_user(None, nexus_name="测试账号")
    assert "测试账号" in navigation._nexus_action.text()
    assert "测试账号" in navigation._user_name.text()
    assert "未连接" in navigation._provider_action.text()


def test_restricted_build_disables_personal_keys_but_allows_offline_preferences_and_disconnect(tmp_path, own_window):
    transport = Transport(response({"user_id": 41, "name": "本机记录"}))
    factory = partial(build_nexus_client, transport=transport)
    repository = ConfigRepository(
        tmp_path / "nexus.ini", legacy_path=tmp_path / "legacy", credential_store=MemoryStore()
    )
    testing = NexusConfig(repository, client_factory=factory)
    testing.apply(testing.preferences, verified=testing.verify(KEY, generation=0), generation=0)
    config = NexusConfig(repository, client_factory=factory, personal_testing=False)
    service, dialog = _dialog(
        QApplication.instance(), _preferences(tmp_path), nexus_config=config, initial_section="nexus"
    )
    try:
        own_window(dialog)
        page = dialog._settings_pages[SettingsSection.NEXUS]
        assert not page.key_edit.isEnabled() and not page.test_button.isEnabled()
        assert page.key_edit.isHidden() and page.test_button.isHidden()
        assert page.connection_badge.text() == "仅离线"
        assert "离线打包" in page.test_status.text() and "本机记录" in page.account_label.text()
        page.output_edit.setText("D:/成品")
        assert dialog.apply_draft() and config.preferences.output_dir == "D:/成品"
        assert page.disconnect_check.isEnabled()
        page.disconnect_check.click()
        assert dialog.apply_draft() and not config.account
        assert not page.key_edit.isEnabled() and len(transport.calls) == 1
    finally:
        dialog.reject()
        service.close()


def test_narrow_form_wraps_long_names_and_preserves_choices_when_theme_changes(settings, own_window, monkeypatch):
    dialog, _, config, transport = settings
    name = "<b>北境之旅汉化小组</b>" * 3
    transport.results = iter([response({"user_id": 41, "name": name})])
    config.apply(config.preferences, verified=config.verify(KEY, generation=0), generation=0)
    scroll = own_window(QScrollArea())
    scroll.setWidgetResizable(True)
    page = NexusSettingsPage(NexusSettingsDraft(config))
    scroll.setWidget(page)
    scroll.resize(330, 440)
    scroll.show()
    app = QApplication.instance()
    theme = dialog._theme_service
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: "D:/汉化包")
    choose = next(button for button in page.findChildren(QPushButton) if button.accessibleName() == "选择汉化包文件夹")
    choose.click()
    page.sync_check.setChecked(True)
    for mode in (ThemeMode.DARK, ThemeMode.LIGHT):
        theme.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False)
        apply_layout_font(scroll, theme.snapshot(), 14)
        settle_layout(app)
        assert page.account_label.textFormat() is Qt.TextFormat.PlainText
        assert page.account_label.text() == name
        assert page.account_label.height() >= page.account_label.heightForWidth(page.account_label.width())
        assert scroll.horizontalScrollBar().maximum() == 0
        assert page.output_edit.text() == "D:/汉化包" and page.sync_check.isChecked()
        assert not choose.icon().isNull()
        scroll.ensureWidgetVisible(page.sync_check)
        settle_layout(app)
        center = page.sync_check.mapTo(scroll.viewport(), page.sync_check.rect().center())
        assert scroll.viewport().rect().contains(center)
    assert len(transport.calls) == 1
