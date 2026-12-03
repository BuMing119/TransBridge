"""Regression tests for Plan A Fluent NavigationRail visual polish."""

from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPointF
from PyQt6.QtGui import QColor, QEnterEvent, QImage, QPalette
from PyQt6.QtWidgets import QApplication, QToolButton
import pytest

from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.ui.foundation.adapters import ThemeView
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.theme_service import ThemeService
from transbridge.ui.shell import navigation_button
from transbridge.ui.shell.navigation_button import (
    NAV_ICON_LEFT,
    NAV_PRIMARY_HEIGHT,
    NAV_RAIL_MARGIN_X,
    NAV_RAIL_WIDTH,
    NAV_RIGHT_PADDING,
    NAV_UPDATE_DOT_SIZE,
    NAV_UTILITY_HEIGHT,
    NavigationButton,
    NavigationDivider,
    blend_colors,
    neutral_hover_color,
    selected_fill_color,
)
from transbridge.ui.shell.navigation_rail import NavigationRail

_APP = QApplication.instance() or QApplication([])


@pytest.fixture(params=[ThemeMode.LIGHT, ThemeMode.DARK])
def themed_rail(request):
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=request.param, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(_APP, create_builtin_registry(), preferences)
    service.start()
    theme_view = ThemeView(service)
    rail = NavigationRail(theme_view=theme_view)
    rail.take_header_account().deleteLater()
    rail.set_current_page(2)
    rail.resize(rail.width(), 540)
    rail.show()
    _APP.processEvents()
    yield rail, service.snapshot().palette
    rail.close()
    rail.deleteLater()
    theme_view.close()
    _APP.processEvents()
    service.close()


def _pixel_at(image: QImage, x: int, y: int) -> QColor:
    scale = image.devicePixelRatio()
    return image.pixelColor(round(x * scale), round(y * scale))


def _leftmost_icon_pixel(image, row_y: int, x_start: int, x_end: int, background: QColor) -> int:
    for x in range(x_start, x_end):
        for y in range(row_y - 7, row_y + 8):
            if _pixel_at(image, x, y) != background:
                return x
    raise AssertionError("no non-background icon pixel found")


def _close_color(first: QColor, second: QColor, tolerance: int = 8) -> bool:
    return (
        abs(first.red() - second.red()) <= tolerance
        and abs(first.green() - second.green()) <= tolerance
        and abs(first.blue() - second.blue()) <= tolerance
    )


def test_navigation_rail_geometry_hierarchy_and_full_width_alignment(themed_rail) -> None:
    rail, _palette = themed_rail
    expected_inner_width = rail.contentsRect().width() - 2 * NAV_RAIL_MARGIN_X

    assert rail.width() == NAV_RAIL_WIDTH
    assert expected_inner_width == NAV_RAIL_WIDTH - 2 * NAV_RAIL_MARGIN_X - 1
    primary_buttons = rail._page_buttons
    utility_buttons = [button for button in rail.findChildren(QToolButton) if button.property("tbNavIntent") is True]
    divider = rail.findChild(NavigationDivider, "tbNavigationDivider")

    assert len(primary_buttons) == 3
    assert len(utility_buttons) == 4
    assert divider is not None and divider.isVisible()

    for button in [*primary_buttons, *utility_buttons]:
        assert button.x() == NAV_RAIL_MARGIN_X
        assert button.width() == expected_inner_width

    for button in primary_buttons:
        assert button.height() >= NAV_PRIMARY_HEIGHT

    for button in utility_buttons:
        assert button.height() == NAV_UTILITY_HEIGHT
        assert button.height() < primary_buttons[0].height()

    assert primary_buttons[-1].geometry().bottom() < divider.y()
    assert divider.geometry().bottom() < utility_buttons[0].y()


def test_checked_primary_button_draws_independent_pill_without_corner_hooks(themed_rail) -> None:
    rail, palette = themed_rail
    start_button = rail._page_buttons[0]
    assert start_button.isChecked()
    start_button.clearFocus()
    _APP.processEvents()

    image = start_button.grab().toImage()
    accent = palette.color(QPalette.ColorRole.Link)
    selected_bg = selected_fill_color(palette)
    hover_bg = neutral_hover_color(palette)
    assert selected_bg != hover_bg

    # Independent centered 3x18 pill at left edge.
    pill_pixel = _pixel_at(image, 1, start_button.height() // 2)
    assert _close_color(pill_pixel, accent)

    # Corner pixels must not show the old QSS border-left + border-radius hook artifact.
    assert not _close_color(_pixel_at(image, 1, 1), accent)
    assert not _close_color(_pixel_at(image, 1, start_button.height() - 2), accent)

    # Interior fill uses the accent-tinted selected surface.
    interior = _pixel_at(image, start_button.width() - 8, start_button.height() // 2)
    assert _close_color(interior, selected_bg)


def test_update_button_and_navigation_buttons_share_icon_axis_and_available_dot(themed_rail) -> None:
    rail, palette = themed_rail
    surface = palette.color(QPalette.ColorRole.Base)
    settings_button = next(
        button
        for button in rail.findChildren(QToolButton)
        if isinstance(button, NavigationButton) and button.text() == "设置"
    )
    update_button = rail._update_button
    settings_button.clearFocus()
    update_button.clearFocus()
    _APP.processEvents()

    rail_image = rail.grab().toImage()
    x_min = NAV_RAIL_MARGIN_X + NAV_ICON_LEFT - 2
    x_max = NAV_RAIL_MARGIN_X + NAV_ICON_LEFT + 14
    settings_icon_x = _leftmost_icon_pixel(rail_image, settings_button.geometry().center().y(), x_min, x_max, surface)
    update_icon_x = _leftmost_icon_pixel(rail_image, update_button.geometry().center().y(), x_min, x_max, surface)
    assert abs(settings_icon_x - update_icon_x) <= 2

    idle_image = update_button.grab().toImage()
    rail.set_update_available(True, "1.2.0")
    _APP.processEvents()
    available_image = update_button.grab().toImage()
    assert available_image != idle_image

    dot_x = round(update_button.width() - NAV_RIGHT_PADDING - NAV_UPDATE_DOT_SIZE / 2.0)
    dot_y = update_button.height() // 2
    assert _close_color(_pixel_at(available_image, dot_x, dot_y), palette.color(QPalette.ColorRole.Link))


def test_utility_navigation_button_hover_animates_without_layout_shift(themed_rail) -> None:
    rail, palette = themed_rail
    settings_button = next(
        button
        for button in rail.findChildren(QToolButton)
        if isinstance(button, NavigationButton) and button.text() == "设置"
    )
    settings_button.clearFocus()
    _APP.processEvents()
    size = settings_button.size()
    idle = settings_button.grab().toImage()

    point = QPointF(8, 8)
    _APP.sendEvent(settings_button, QEnterEvent(point, point, point))
    settings_button._hover.setCurrentTime(75)
    assert 0.0 < settings_button._hover.currentValue() < 1.0
    assert settings_button.grab().toImage() != idle
    settings_button._hover.setCurrentTime(settings_button._hover.duration())
    sample_x = settings_button.geometry().right() - 12
    sample_y = settings_button.geometry().center().y()
    hovered = _pixel_at(rail.grab().toImage(), sample_x, sample_y)
    assert _close_color(hovered, neutral_hover_color(palette), tolerance=2)

    _APP.sendEvent(settings_button, QEvent(QEvent.Type.Leave))
    settings_button._hover.setCurrentTime(150)
    assert settings_button._hover.currentValue() == 0.0
    assert settings_button.grab().toImage() == idle
    assert settings_button.size() == size


def test_page_activation_blends_from_the_rail_surface(themed_rail) -> None:
    rail, palette = themed_rail
    button = rail._paratranz_button
    button_palette = button.palette()
    accent = button_palette.color(QPalette.ColorRole.Link)
    accent.setAlphaF(0.5)
    button_palette.setColor(QPalette.ColorRole.Link, accent)
    button.setPalette(button_palette)
    rail.set_current_page(1)
    button._active.setCurrentTime(button._active.duration() // 5)
    progress = button._active.currentValue()
    assert 0.0 < progress < 1.0
    expected = blend_colors(palette.color(QPalette.ColorRole.Base), selected_fill_color(button_palette), progress)
    bounds = button.geometry()
    image = rail.grab().toImage()
    actual = _pixel_at(image, bounds.right() - 6, bounds.center().y())
    assert _close_color(actual, expected, tolerance=2)
    indicator = _pixel_at(image, bounds.left() + 1, bounds.center().y())
    assert _close_color(indicator, blend_colors(expected, accent, progress * accent.alphaF()), tolerance=2)


def test_palette_changes_mid_animation_and_reuses_fixed_pens_on_following_frames(themed_rail):
    rail, _palette = themed_rail
    button = rail._paratranz_button
    rail.set_current_page(1)
    button._active.setCurrentTime(60)
    button.setFocus()
    before = button.grab().toImage()
    changed = button.palette()
    changed.setColor(QPalette.ColorRole.Highlight, QColor("magenta"))
    changed.setColor(QPalette.ColorRole.Link, QColor("cyan"))
    button.setPalette(changed)
    assert 0 < button._active.currentValue() < 1
    assert before != button.grab().toImage()
    assert button._paint.focus_pen.color() == changed.link().color()
    divider = rail.findChild(NavigationDivider)
    divider.grab()

    with (
        patch.object(navigation_button, "QPen", wraps=navigation_button.QPen) as build_pen,
        patch.object(navigation_button, "neutral_hover_color", wraps=neutral_hover_color) as build_hover,
    ):
        button._active.setCurrentTime(90)
        assert button.grab().toImage() != before
        assert not divider.grab().isNull()
        build_pen.assert_not_called()
        build_hover.assert_not_called()
