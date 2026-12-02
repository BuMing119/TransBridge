from PyQt6.QtGui import QTextDocument
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from transbridge.ui.foundation.builtins import DEFAULT_THEME_ID, create_builtin_registry
from transbridge.ui.foundation.components.translation_progress_legend import TranslationProgressLegend
from transbridge.ui.foundation.model import ThemeScheme
from transbridge.ui.foundation.qt_palette import compile_palette
from transbridge.ui.shell.file_desk_view import FileDeskState, FileDeskView
from transbridge.ui.shell.start_center import StartCenterViewState, StartCenterWidget, StartDestinationState
from transbridge.ui.shell.start_translation_progress import TranslationProgressBar, stage_colors


@pytest.mark.parametrize(
    ("translated", "proofread", "questionable", "expected"),
    [
        (60, 20, 15, ("green", "blue", "yellow", "track")),
        (100, 0, 0, ("blue", "blue", "blue", "blue")),
        (100, 100, 0, ("green", "green", "green", "green")),
        (0, 0, 100, ("yellow", "yellow", "yellow", "yellow")),
        (0, 0, 0, ("track", "track", "track", "track")),
    ],
)
def test_stage_colors_share_one_track(layout_app, translated, proofread, questionable, expected):
    bar = TranslationProgressBar()
    bar.resize(200, 8)
    bar.set_counts(100, translated, proofread, questionable)
    bar.show()
    try:
        settle_layout(layout_app)
        blue, green, yellow = stage_colors(bar.palette())
        colors = {"blue": blue, "green": green, "yellow": yellow, "track": bar.palette().mid().color()}
        frame = bar.grab().toImage()
        scale = frame.devicePixelRatio()
        for x, name in zip((20, 80, 135, 180), expected, strict=True):
            assert frame.pixelColor(round(x * scale), round(4 * scale)).rgb() == colors[name].rgb()
        assert f"已校对 {proofread} 条" in bar.accessibleDescription()
        assert f"有疑问 {questionable} 条" in bar.toolTip()
    finally:
        bar.close()


def test_translation_progress_legends_show_palette_colours_on_both_surfaces(layout_app):
    start = StartCenterWidget()
    start.render(
        StartCenterViewState(
            StartDestinationState.START_CENTER_USER_REQUESTED,
            revision=1,
            active_project_name="Mod",
            active_total=100,
            active_translated=60,
        )
    )
    desk = FileDeskView()
    desk.set_state(FileDeskState(source_name="Mod.esp", total_count=100, translated_count=60))
    surfaces = (start, desk)
    registry = create_builtin_registry()
    try:
        for surface in surfaces:
            surface.resize(850, 650)
            surface.show()
        for scheme in (ThemeScheme.LIGHT, ThemeScheme.DARK, ThemeScheme.LIGHT):
            palette = compile_palette(registry.resolve(DEFAULT_THEME_ID, scheme))
            layout_app.setPalette(palette)
            settle_layout(layout_app)
            for surface in surfaces:
                legend = surface.findChild(TranslationProgressLegend)
                assert legend is not None and legend.isVisible()
                assert "有疑问 0 条" in legend.toolTip()
                text = QTextDocument()
                text.setHtml(legend.text())
                assert text.toPlainText().split() == ["●", "已翻译", "●", "已校对", "●", "有疑问"]
                cursor = text.find("●")
                for color in stage_colors(palette):
                    assert cursor.charFormat().foreground().color().rgb() == color.rgb()
                    cursor = text.find("●", cursor)
    finally:
        for surface in surfaces:
            surface.close()
            surface.deleteLater()
