from __future__ import annotations

import os
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QSize
from PyQt6.QtGui import QColor, QIcon, QPalette
from PyQt6.QtWidgets import QApplication, QWidget
import pytest

from transbridge.ui.foundation import tabler_icons
from transbridge.ui.foundation.tabler_icons import tabler_icon, tabler_pixmap, tabler_pixmaps


@pytest.fixture(scope="module", autouse=True)
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize(
    "icon_id",
    (
        "layout-dashboard",
        "language",
        "plus",
        "minus",
        "list-details",
        "circle-dashed",
        "clock-hour-3",
        "circle-check",
        "settings",
        "help-circle",
        "info-circle",
        "home",
        "folder",
        "package",
        "arrow-left",
        "chevron-right",
        "alert-triangle",
    ),
)
def test_bundled_tabler_icon_renders_transparent_vector_pixmap(icon_id: str) -> None:
    pixmap = tabler_pixmap(icon_id, 24, QColor("#2563EB"), dpr=1.0)

    assert not pixmap.isNull()
    assert pixmap.size().width() == pixmap.size().height() == 24
    assert pixmap.toImage().pixelColor(0, 0).alpha() == 0


def test_unknown_tabler_icon_is_rejected() -> None:
    with pytest.raises(KeyError, match="unknown Tabler icon"):
        tabler_pixmap("not-an-icon", 24, QColor("#2563EB"))


@pytest.mark.parametrize(
    ("semantic", "normal_role", "active_role", "renders"),
    [
        ("navigation", QPalette.ColorRole.Text, QPalette.ColorRole.Link, 3),
        ("accent", QPalette.ColorRole.Link, QPalette.ColorRole.Link, 2),
        ("success", QPalette.ColorRole.LinkVisited, QPalette.ColorRole.LinkVisited, 2),
        ("on-accent", QPalette.ColorRole.ButtonText, QPalette.ColorRole.ButtonText, 2),
    ],
)
def test_icon_renders_once_per_color_and_preserves_modes(semantic, normal_role, active_role, renders):
    widget = QWidget()
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Text, QColor("red"))
    palette.setColor(QPalette.ColorRole.Link, QColor("green"))
    palette.setColor(QPalette.ColorRole.LinkVisited, QColor("blue"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("white"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("gray"))
    with patch.object(tabler_icons, "QSvgRenderer", wraps=tabler_icons.QSvgRenderer) as renderer:
        icon = tabler_icon(widget, "folder", 24, semantic=semantic, palette=palette)
        assert renderer.call_count == renders

    dpr = widget.devicePixelRatioF()
    disabled = palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
    for mode, state, color in (
        (QIcon.Mode.Normal, QIcon.State.Off, palette.color(normal_role)),
        (QIcon.Mode.Normal, QIcon.State.On, palette.color(active_role)),
        (QIcon.Mode.Active, QIcon.State.Off, palette.color(active_role)),
        (QIcon.Mode.Active, QIcon.State.On, palette.color(active_role)),
        (QIcon.Mode.Selected, QIcon.State.On, palette.color(active_role)),
        (QIcon.Mode.Disabled, QIcon.State.Off, disabled),
    ):
        expected = tabler_pixmap("folder", 24, color, dpr=dpr)
        assert icon.pixmap(QSize(24, 24), dpr, mode, state).toImage() == expected.toImage()


def test_render_reuse_is_local_to_one_icon_size_and_scale():
    color = QColor("red")
    with patch.object(tabler_icons, "QSvgRenderer", wraps=tabler_icons.QSvgRenderer) as renderer:
        small, scaled, again = tabler_pixmaps("folder", 16, (color, 1.0), (color, 1.5), (QColor(color), 1.0))
        assert renderer.call_count == 2
        assert small.toImage() == again.toImage()
        assert small.width() == 16 and small.devicePixelRatioF() == 1.0
        assert scaled.width() == 24 and scaled.devicePixelRatioF() == 1.5
        (large,) = tabler_pixmaps("folder", 24, (color, 1.0))
        (other,) = tabler_pixmaps("home", 24, (color, 1.0))
        assert large.width() == 24 and large.devicePixelRatioF() == 1.0
        assert large.toImage() != other.toImage()
        assert renderer.call_count == 4


@pytest.mark.parametrize("use_override", [False, True])
def test_icon_palette_override_preserves_default_widget_palette_behavior(use_override: bool) -> None:
    widget = QWidget()
    widget_palette = QPalette(widget.palette())
    widget_palette.setColor(QPalette.ColorRole.Text, QColor("#a02030"))
    widget_palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#718096"))
    widget.setPalette(widget_palette)
    override = QPalette(widget_palette)
    override.setColor(QPalette.ColorRole.Text, QColor("#128644"))
    override.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#98aabb"))
    expected = override if use_override else widget_palette

    icon = tabler_icon(widget, "folder", 24, **({"palette": override} if use_override else {}))

    for mode, group in (
        (QIcon.Mode.Normal, QPalette.ColorGroup.Active),
        (QIcon.Mode.Disabled, QPalette.ColorGroup.Disabled),
    ):
        image = icon.pixmap(24, 24, mode, QIcon.State.Off).toImage()
        colour = expected.color(group, QPalette.ColorRole.Text).name()
        matching = sum(
            image.pixelColor(x, y).alpha() > 240 and image.pixelColor(x, y).name() == colour
            for x in range(image.width())
            for y in range(image.height())
        )
        assert matching > 10
    assert widget.palette() == widget_palette
