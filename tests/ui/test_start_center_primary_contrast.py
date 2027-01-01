"""Task cards retain readable text and artwork through theme and state changes."""

from collections import Counter
from types import SimpleNamespace

from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QColor, QIcon, QPalette
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.ui.foundation.accessibility import contrast_ratio
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.model import ThemeScheme
from transbridge.ui.foundation.theme_service import ThemeApplyStatus, ThemePreference, ThemeService
from transbridge.ui.shell.start_center import StartCenterViewState, StartCenterWidget, StartDestinationState
from transbridge.ui.shell.start_page_actions import bind_start_page_actions


def _opaque_colour(pixmap):
    image = pixmap.toImage()
    colours = Counter(
        image.pixelColor(x, y).name()
        for x in range(image.width())
        for y in range(image.height())
        if image.pixelColor(x, y).alpha() > 240
    )
    return colours.most_common(1)[0][0]


def _rendered_colours(view, label):
    rectangle = label.rect().translated(label.mapTo(view, QPoint()))
    image = view.grab().toImage().copy(rectangle)
    return Counter(image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height()))


@pytest.mark.parametrize("mode", [ThemeMode.LIGHT, ThemeMode.DARK])
def test_primary_card_has_readable_text_and_icons_across_theme_switch_and_disabled_state(layout_app, mode):
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=mode, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(layout_app, create_builtin_registry(), preferences)
    assert service.start().status is not ThemeApplyStatus.FAILED
    view = StartCenterWidget()
    view.render(StartCenterViewState(StartDestinationState.START_CENTER_EMPTY, revision=1))
    view.resize(850, 650)
    view.show()
    try:
        for current in (mode, ThemeMode.DARK if mode is ThemeMode.LIGHT else ThemeMode.LIGHT):
            result = service.set_preference(ThemePreference(current, DEFAULT_THEME_ID), persist=False)
            assert result.status is not ThemeApplyStatus.FAILED
            assert result.snapshot.effective_scheme is (
                ThemeScheme.LIGHT if current is ThemeMode.LIGHT else ThemeScheme.DARK
            )
            settle_layout(layout_app)
            primary = view.choose_plugin_button
            expected = layout_app.palette().color(QPalette.ColorRole.Base).name()
            background = layout_app.palette().color(QPalette.ColorRole.Link).name()
            sample = primary.mapTo(view, QPoint(primary.width() // 2, 4))
            assert view.grab().toImage().pixelColor(sample).name() == background
            assert contrast_ratio(expected, background) >= 4.5
            # Antialiased small Chinese glyphs need not contain many fully opaque foreground pixels.
            target_rgb = QColor(expected).getRgb()[:3]
            colours = _rendered_colours(view, primary)
            near_foreground = sum(
                count
                for value, count in colours.items()
                if max(abs(a - b) for a, b in zip(QColor(value).getRgb()[:3], target_rgb, strict=True)) <= 20
            )
            assert near_foreground >= 10, (current, expected, colours.most_common(5))
            primary.setEnabled(False)
            settle_layout(layout_app)
            disabled_background = layout_app.palette().color(QPalette.ColorRole.Button).name()
            assert view.grab().toImage().pixelColor(sample).name() == disabled_background
            primary.setEnabled(True)
            settle_layout(layout_app)
            assert view.grab().toImage().pixelColor(sample).name() == background
    finally:
        view.close()
        service.close()


def test_start_page_theme_button_switches_and_persists_both_schemes(layout_app):
    saved = []
    messages = []
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=()),
        save_theme_preference=lambda mode, key: saved.append((mode, key)) or SimpleNamespace(saved=True),
    )
    service = ThemeService(layout_app, create_builtin_registry(), preferences)
    view = StartCenterWidget()
    try:
        service.start()

        def display(text, *, error):
            messages.append((text, error))

        bind_start_page_actions(
            SimpleNamespace(start_center=view, ui_foundation=SimpleNamespace(theme=service), show_message=display)
        )
        button = view._landing_page._theme_button
        for mode, scheme in ((ThemeMode.DARK, ThemeScheme.DARK), (ThemeMode.LIGHT, ThemeScheme.LIGHT)):
            button.click()
            settle_layout(layout_app)
            assert service.snapshot().effective_scheme == scheme
            assert saved[-1] == (mode, DEFAULT_THEME_ID)
        assert not messages
        preferences.save_theme_preference = lambda *_: SimpleNamespace(saved=False, diagnostic_code="failed")
        button.click()
        settle_layout(layout_app)
        current = "深色" if service.snapshot().effective_scheme == ThemeScheme.DARK else "浅色"
        assert messages == [(f"未能保存配色，当前使用{current}主题。", True)]
    finally:
        view.close()
        view.deleteLater()
        service.close()


def test_secondary_task_card_icons_refresh_with_theme_and_enabled_state(layout_app):
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(layout_app, create_builtin_registry(), preferences)
    service.start()
    view = StartCenterWidget()
    view.render(
        StartCenterViewState(StartDestinationState.START_CENTER_USER_REQUESTED, revision=1, active_project_name="Mod")
    )
    view.resize(720, 580)
    view.show()
    settle_layout(layout_app)
    try:
        for mode in (ThemeMode.LIGHT, ThemeMode.DARK, ThemeMode.LIGHT):
            service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False)
            settle_layout(layout_app)
            icon = view._landing_page._new_from_file.icon()
            for group, icon_mode in (
                (QPalette.ColorGroup.Active, QIcon.Mode.Normal),
                (QPalette.ColorGroup.Disabled, QIcon.Mode.Disabled),
            ):
                role = QPalette.ColorRole.Link if group == QPalette.ColorGroup.Active else QPalette.ColorRole.Text
                expected = layout_app.palette().color(group, role).name()
                assert _opaque_colour(icon.pixmap(16, 16, icon_mode)) == expected
    finally:
        view.close()
        view.deleteLater()
        service.close()
