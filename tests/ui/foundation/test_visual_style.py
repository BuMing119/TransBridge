from __future__ import annotations

from pathlib import Path
import re

from PyQt6.QtCore import QRect
from PyQt6.QtGui import QColor, QImage, QPainter, QPalette
from PyQt6.QtWidgets import QApplication, QFrame, QLabel, QMenu, QStyle, QStyleOptionMenuItem, QVBoxLayout, QWidget
import pytest

from transbridge.config.paratranz_credentials import UnavailableCredentialStore
from transbridge.config.repository import ConfigRepository
from transbridge.config.ui_preferences import ThemeMode, UiPreferenceRepository
from transbridge.ui.foundation import theme_service as theme_service_module
from transbridge.ui.foundation.accessibility import contrast_ratio
from transbridge.ui.foundation.builtins import DEFAULT_THEME_ID, create_builtin_registry
from transbridge.ui.foundation.model import ThemeScheme
from transbridge.ui.foundation.palette_refresh import refresh_palette_styles
from transbridge.ui.foundation.theme_service import ThemeApplyStatus, ThemePreference, ThemeService
from transbridge.ui.foundation.visual_style import compile_application_stylesheet


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _preferences(path: Path) -> UiPreferenceRepository:
    return UiPreferenceRepository(
        ConfigRepository(path, legacy_path=path, credential_store=UnavailableCredentialStore())
    )


def test_theme_service_installs_one_compiled_skin_and_restores_previous_style(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    original = qapp.styleSheet()
    preferences = _preferences(tmp_path / "visual.ini")
    assert preferences.save_theme_preference(ThemeMode.LIGHT, DEFAULT_THEME_ID).saved
    service = ThemeService(qapp, create_builtin_registry(), preferences)
    started = service.start()

    assert started.snapshot is not None
    assert started.snapshot.effective_scheme is ThemeScheme.LIGHT
    light = qapp.styleSheet()
    assert 'QToolButton[tbNavItem="true"]:checked' in light
    assert 'QToolButton[tbNavIntent="true"]:hover' in light
    assert "QPushButton#tbNavigationUser:hover" in light
    assert "QPushButton#tbNavigationUser:focus" in light
    assert 'QLabel[tbAvatar="true"]' in light
    assert 'QLabel[tbConnectionState="online"]' in light
    assert 'QMenuBar[tbComponentKind="menu"]' in light
    assert 'QMenuBar[tbComponentKind="menu"]::item:selected' in light
    assert 'QPushButton[tbSummaryItem="true"]' in light
    assert 'QTableView[tbComponentKind="table"]' in light
    assert '*[tbTaskDialog="true"]' in light
    assert 'QTabWidget[tbComponentKind="tabs"]::pane' in light
    assert 'QPushButton[tbComponentKind="button"][tbTaskPrimary="true"]' in light
    assert "QMenu::item:selected:enabled" in light
    assert "QMenu::item:selected:disabled" in light
    assert not re.search(r"#[0-9A-Fa-f]{6,8}\b", light)
    assert "palette(light)" in light
    primary_rule = re.search(r'QPushButton\[tbSemanticState="primary"\].*?\{(.*?)\}', light, re.DOTALL)
    assert primary_rule is not None
    assert "color: palette(base);" in primary_rule.group(1)
    assert "background: palette(link);" in primary_rule.group(1)

    stylesheet_applies: list[str] = []
    real_set_stylesheet = qapp.setStyleSheet

    def count_stylesheet_apply(stylesheet: str) -> None:
        stylesheet_applies.append(stylesheet)
        real_set_stylesheet(stylesheet)

    monkeypatch.setattr(qapp, "setStyleSheet", count_stylesheet_apply)
    for mode, scheme in ((ThemeMode.DARK, ThemeScheme.DARK), (ThemeMode.LIGHT, ThemeScheme.LIGHT)):
        result = service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False)
        assert result.status is ThemeApplyStatus.APPLIED
        assert result.snapshot is not None
        assert result.snapshot.effective_scheme is scheme
        assert compile_application_stylesheet(result.snapshot) == light
        assert qapp.styleSheet() == light
    assert stylesheet_applies == []
    assert len(service._stylesheet_cache) == 2

    service.close()
    assert qapp.styleSheet() == original


def test_start_center_and_file_desk_repaint_surfaces_with_the_new_palette(qapp, tmp_path: Path) -> None:
    preferences = _preferences(tmp_path / "surfaces.ini")
    assert preferences.save_theme_preference(ThemeMode.LIGHT, DEFAULT_THEME_ID).saved
    service = ThemeService(qapp, create_builtin_registry(), preferences)
    host = QWidget()
    layout = QVBoxLayout(host)
    cards = [QFrame(host), QFrame(host)]
    brand_tiles = [QLabel(host), QLabel(host)]
    for widget, name in zip(
        [*cards, *brand_tiles],
        ("startCenterCurrent", "fileDeskSourceCard", "startBrandTile", "fileDeskBrandTile"),
        strict=True,
    ):
        widget.setObjectName(name)
        widget.setFixedSize(160, 80)
        layout.addWidget(widget)

    original_palette = qapp.palette()
    try:
        assert service.start().snapshot is not None
        host.show()
        for mode in (ThemeMode.LIGHT, ThemeMode.DARK, ThemeMode.LIGHT):
            result = service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False)
            assert result.snapshot is not None
            palette = result.snapshot.palette
            qapp.processEvents()
            for card in cards:
                image = card.grab().toImage()
                scale = image.devicePixelRatio()
                assert image.pixelColor(round(12 * scale), round(12 * scale)) == palette.base().color()
                assert image.pixelColor(round(148 * scale), round(68 * scale)) != palette.base().color()
            for tile in brand_tiles:
                image = tile.grab().toImage()
                assert image.pixelColor(image.width() // 2, image.height() // 2) == palette.link().color()
    finally:
        host.close()
        service.close()
        qapp.setPalette(original_palette)


def test_selected_menu_text_uses_readable_palette_roles_for_each_state(qapp, tmp_path):
    original = qapp.palette()
    service = ThemeService(qapp, create_builtin_registry(), _preferences(tmp_path / "menus.ini"))
    menu = QMenu()
    action = menu.addAction("████████")
    try:
        service.start()
        for mode in (ThemeMode.LIGHT, ThemeMode.DARK, None):
            if mode is None:
                palette = QPalette(qapp.palette())
                palette.setColor(QPalette.ColorRole.HighlightedText, QColor("yellow"))
                palette.setColor(QPalette.ColorRole.Highlight, QColor("black"))
                qapp.setPalette(palette)
                refresh_palette_styles(qapp)
            else:
                service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False)
            menu.ensurePolished()
            for enabled in (True, False):
                action.setEnabled(enabled)
                option = QStyleOptionMenuItem()
                menu.initStyleOption(option, action)
                option.state |= QStyle.StateFlag.State_Selected
                option.rect = QRect(0, 0, 180, 40)
                image = QImage(option.rect.size(), QImage.Format.Format_ARGB32)
                image.fill(QColor("transparent"))
                painter = QPainter(image)
                menu.style().drawControl(QStyle.ControlElement.CE_MenuItem, option, painter, menu)
                painter.end()
                colors = {image.pixel(x, y) for x in range(8, 160) for y in range(8, 32)}
                group = QPalette.ColorGroup.Active if enabled else QPalette.ColorGroup.Disabled
                role = QPalette.ColorRole.HighlightedText if enabled else QPalette.ColorRole.Text
                text = menu.palette().color(group, role)
                background = menu.palette().color(group, QPalette.ColorRole.Highlight)
                assert text.rgb() in colors and background.rgb() in colors
                if enabled:
                    assert contrast_ratio(text.name(), background.name()) >= 4.5
    finally:
        menu.close()
        service.close()
        qapp.setPalette(original)


def test_stylesheet_apply_failure_restores_last_good_skin(qapp, tmp_path: Path, monkeypatch) -> None:
    service = ThemeService(qapp, create_builtin_registry(), _preferences(tmp_path / "failure.ini"))
    service.start()
    before_snapshot = service.snapshot()
    before_stylesheet = qapp.styleSheet()
    real_compile = theme_service_module.compile_application_stylesheet
    monkeypatch.setattr(
        "transbridge.ui.foundation.theme_service.compile_application_stylesheet",
        lambda snapshot: f"{real_compile(snapshot)}\n/* {snapshot.effective_scheme.value} */",
    )
    service._stylesheet_cache.clear()
    real_set_stylesheet = qapp.setStyleSheet
    calls = 0

    def fail_after_apply(stylesheet: str) -> None:
        nonlocal calls
        calls += 1
        real_set_stylesheet(stylesheet)
        if calls == 1:
            raise RuntimeError("injected stylesheet apply failure")

    monkeypatch.setattr(qapp, "setStyleSheet", fail_after_apply)
    result = service.set_preference(ThemePreference(ThemeMode.DARK, DEFAULT_THEME_ID), persist=False)

    assert result.snapshot is before_snapshot
    assert "theme_apply_failed" in result.diagnostics
    assert qapp.styleSheet() == before_stylesheet
    service.close()
