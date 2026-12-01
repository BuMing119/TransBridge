import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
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
