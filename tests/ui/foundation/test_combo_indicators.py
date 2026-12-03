"""Verify that each themed selector paints one visible indicator."""

from types import SimpleNamespace

from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QComboBox, QStyle, QStyleOptionComboBox
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.ui.foundation.accessibility import ContrastRole, contrast_ratio
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.foundation.theme_service import ThemePreference, ThemeService
from transbridge.ui.operations.export_format_combo import ExportFormatComboBox


def _indicator_layers(combo):
    option = QStyleOptionComboBox()
    combo.initStyleOption(option)
    control = QStyle.ComplexControl.CC_ComboBox
    arrow = combo.style().subControlRect(control, option, QStyle.SubControl.SC_ComboBoxArrow, combo)
    rendered = combo.grab()
    surface = combo.palette().base().color()

    # Render the style without the subclass's paintEvent to detect a native arrow
    # underneath a manually drawn one, even when the two glyphs overlap.
    native = rendered.copy()
    native.fill(surface)
    with QPainter(native) as painter:
        combo.style().drawComplexControl(control, option, painter, combo)

    # Inspect the centre of Qt's arrow subcontrol, excluding its frame and separator.
    inset_x, inset_y = arrow.width() // 6, arrow.height() // 4
    region = QRectF(arrow.adjusted(inset_x, inset_y, -inset_x, -inset_y))
    scale = rendered.devicePixelRatio()
    pixels = QRectF(region.topLeft() * scale, region.size() * scale).toAlignedRect()

    def contrasting_pixels(pixmap):
        image = pixmap.toImage()
        minimum_ratio = ContrastRole.UI_COMPONENT.minimum_ratio
        mask = set()
        for y in range(pixels.top(), pixels.bottom() + 1):
            background = image.pixelColor(pixels.left(), y).getRgb()
            for x in range(pixels.left(), pixels.right() + 1):
                if contrast_ratio(image.pixelColor(x, y).getRgb(), background) >= minimum_ratio:
                    mask.add((x, y))
        return mask

    return contrasting_pixels(rendered), contrasting_pixels(native)


def _assert_single_glyph(pixels):
    assert pixels, "no visible arrow"
    remaining = pixels.copy()
    pending = [remaining.pop()]
    while pending:
        x, y = pending.pop()
        neighbours = {(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)} & remaining
        pending.extend(neighbours)
        remaining.difference_update(neighbours)
    assert not remaining, "multiple disconnected marks in the arrow area"


@pytest.mark.parametrize(
    ("kind", "editable"),
    [(QComboBox, False), (QComboBox, True), (ElidedComboBox, False), (ExportFormatComboBox, False)],
)
def test_one_contrasting_indicator_survives_live_theme_changes(layout_app, kind, editable):
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(layout_app, create_builtin_registry(), preferences)
    service.start()
    combo = kind()
    ComponentStyle.apply_static(combo, ComponentKind.INPUT)
    combo.setEditable(editable)
    combo.addItem("Option")
    combo.show()
    try:
        for mode in (ThemeMode.LIGHT, ThemeMode.DARK, ThemeMode.LIGHT):
            snapshot = service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False).snapshot
            settle_layout(layout_app)
            assert snapshot is not None and snapshot.effective_scheme.value == mode.value
            assert combo.palette().base().color() == snapshot.palette.base().color()
            visible, native = _indicator_layers(combo)
            _assert_single_glyph(visible)
            if kind is QComboBox:
                # Styling ::drop-down alone can suppress Fusion's native arrow.
                _assert_single_glyph(native)
                # QWidget and QPixmap can round antialiased edge pixels differently at fractional scales.
                assert len(visible & native) > len(visible | native) / 2
            else:
                assert not native
    finally:
        combo.close()
        combo.deleteLater()
        settle_layout(layout_app)
        service.close()
