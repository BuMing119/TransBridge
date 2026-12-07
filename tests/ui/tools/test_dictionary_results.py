"""Verify dictionary result rendering, wrapping and lazy row sizing."""

from types import SimpleNamespace

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPalette, QTextCharFormat
from PyQt6.QtWidgets import QStyle, QStyleOptionViewItem
import pytest

from tests.ui.responsive_layout_support import apply_layout_font, settle_layout, themed_layout_app as themed_layout_app
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.ui.foundation.accessibility import contrast_ratio
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.theme_service import ThemeApplyStatus, ThemePreference, ThemeService
from transbridge.ui.tools import dictionary_results
from transbridge.ui.tools.dictionary_results import DictionaryResultsTable


@pytest.fixture
def table(layout_app):
    view = DictionaryResultsTable()
    view.resize(600, 320)
    view.show()
    settle_layout(layout_app)
    try:
        yield view
    finally:
        view.close()
        view.deleteLater()


def _contains_highlight(image, rect, color):
    scale = image.devicePixelRatio()
    return any(
        image.pixelColor(x, y) == color
        for x in range(round(rect.left() * scale), round((rect.right() + 1) * scale))
        for y in range(round(rect.top() * scale), round((rect.bottom() + 1) * scale))
    )


def test_result_highlights_are_literal_bilingual_and_preserve_plain_text(table, layout_app):
    data = ("😀 <b>A.B</b> <axb>", "译文 a.b", "个人库", "A.B.esp")
    table.replace_results((data, ("axb", "axb", "个人库", "axb.esp")), " a.b ")
    settle_layout(layout_app)
    model = table.model()
    indexes = [model.index(0, column) for column in range(model.columnCount())]
    assert tuple(index.data() for index in indexes) == data
    assert tuple(index.data(Qt.ItemDataRole.ToolTipRole) for index in indexes) == data
    assert model.rowCount() == 2  # The presentation does not filter incoming results.
    assert all(not model.flags(index) & Qt.ItemFlag.ItemIsEditable for index in indexes)
    assert table.editTriggers() == table.EditTrigger.NoEditTriggers

    image = table.viewport().grab().toImage()
    color = table.itemDelegate()._formats[QPalette.ColorGroup.Active, False][1].background().color()
    assert [_contains_highlight(image, table.visualRect(index), color) for index in indexes] == [
        True,
        True,
        False,
        False,
    ]
    assert not _contains_highlight(image, table.visualRect(model.index(1, 0)), color)

    table.replace_results((data,), "")
    settle_layout(layout_app)
    image = table.viewport().grab().toImage()
    assert not _contains_highlight(image, table.visualRect(model.index(0, 0)), color)


def test_custom_accent_refreshes_painted_matches_and_respects_state_foregrounds(table, layout_app, monkeypatch):
    table.replace_results((("██ X ██", "", "个人库", "██ X"),), "██ X")
    palette = table.palette()
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#525760"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#f9fafb"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#272737"))
    palette.setColor(QPalette.ColorGroup.Inactive, QPalette.ColorRole.HighlightedText, QColor("#e6eef7"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.HighlightedText, QColor("#adafbc"))
    backgrounds = []
    for accent in ("#ac5d1c", "#028779"):
        palette.setColor(QPalette.ColorRole.Link, QColor(accent))
        table.setPalette(palette)
        settle_layout(layout_app)
        for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive, QPalette.ColorGroup.Disabled):
            for selected in (False, True):
                option = QStyleOptionViewItem()
                option.initFrom(table)
                option.widget = table
                option.rect = QRect(0, 0, table.columnWidth(0), table.rowHeight(0))
                option.state = QStyle.StateFlag.State_None
                if group == QPalette.ColorGroup.Active:
                    option.state |= QStyle.StateFlag.State_Active
                if group != QPalette.ColorGroup.Disabled:
                    option.state |= QStyle.StateFlag.State_Enabled
                if selected:
                    option.state |= QStyle.StateFlag.State_Selected
                image = QImage(option.rect.size(), QImage.Format.Format_ARGB32)
                image.fill(Qt.GlobalColor.transparent)
                painter = QPainter(image)
                table.itemDelegate().paint(painter, option, table.model().index(0, 0))
                painter.end()
                role = QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text
                foreground = palette.color(group, role)
                mark = table.itemDelegate()._formats[group, selected][1]
                background = mark.background().color()
                assert mark.foreground().color() == foreground and mark.fontUnderline()
                assert _contains_highlight(image, option.rect, foreground)
                assert _contains_highlight(image, option.rect, background)
                assert contrast_ratio(foreground.getRgb(), background.getRgb()) >= 4.5
                # The source column always uses the ordinary QTextDocument text
                # path, including when its text happens to match the query.
                image.fill(Qt.GlobalColor.transparent)
                painter = QPainter(image)
                table.itemDelegate().paint(painter, option, table.model().index(0, 3))
                painter.end()
                assert _contains_highlight(image, option.rect, foreground)
                if group == QPalette.ColorGroup.Active and not selected:
                    backgrounds.append(background)
    assert backgrounds[0] != backgrounds[1]

    calls = []
    make_format = dictionary_results._match_format

    def observe(*args):
        calls.append(args)
        return make_format(*args)

    monkeypatch.setattr(dictionary_results, "_match_format", observe)
    for _ in range(3):
        table.viewport().grab()
    assert not calls


@pytest.mark.parametrize(
    ("text", "query", "expected"),
    [
        ("😀\r\nStraße + STRASSE", "strasse", ["Straße", "STRASSE"]),
        ("😀 Test\r\n😀tEsT", "😀test", ["😀tEsT"]),
        ("eﬃxt\r\nffi/ﬃ", "ffi", ["ﬃ", "ffi", "ﬃ"]),
        ("😀 A\r\nB + a\r\nb", "a\r\nb", ["A\u2029B", "a\u2029b"]),
    ],
)
def test_highlight_positions_account_for_casefold_expansion_and_qt_text_offsets(table, text, query, expected):
    table.replace_results(((text, "", "个人库", ""),), query)
    document = dictionary_results._wrapped_document(text, table.font(), 140)
    selections = table.itemDelegate()._highlight(document, text, QTextCharFormat())
    assert [selection.cursor.selectedText() for selection in selections] == expected


def test_open_dictionary_repaints_matches_and_remeasures_when_theme_and_font_change(table, layout_app):
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(layout_app, create_builtin_registry(), preferences)
    service.start()
    original = ("██ X " * 22, "第二列", "个人库", "原始来源.esp")
    table.replace_results((original,), "██ x")
    index = table.model().index(0, 0)
    table.setCurrentIndex(index)
    snapshots = []
    try:
        for mode, points in ((ThemeMode.LIGHT, 10), (ThemeMode.DARK, 14), (ThemeMode.LIGHT, 10)):
            changed = service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False)
            assert changed.status is not ThemeApplyStatus.FAILED
            apply_layout_font(table, changed.snapshot, points)
            settle_layout(layout_app)
            assert table.selectionModel().isSelected(index) and table.font().pointSizeF() == points
            assert index.data(Qt.ItemDataRole.ToolTipRole) == original[0]
            mark = table.itemDelegate()._formats[QPalette.ColorGroup.Active, True][1]
            assert mark.foreground().color() == changed.snapshot.palette.color(QPalette.ColorRole.HighlightedText)
            background = mark.background().color()
            image = table.viewport().grab().toImage()
            area = table.visualRect(index).intersected(table.viewport().rect())
            assert _contains_highlight(image, area, background)
            assert _contains_highlight(image, area, mark.foreground().color())
            snapshots.append((background, table.rowHeight(0)))
        assert snapshots[0] == snapshots[2]
        assert snapshots[1][0] != snapshots[0][0] and snapshots[1][1] > snapshots[0][1]
    finally:
        service.close()


def test_unbroken_bilingual_text_wraps_when_columns_resize(table, layout_app):
    long_text = "ABCD123456" * 24
    table.replace_results((("短词", long_text, "个人库", "fixture.esp"),), "123")
    settle_layout(layout_app)
    initial_widths = [table.columnWidth(column) for column in range(4)]
    initial_height = table.rowHeight(0)
    assert initial_widths[0] > initial_widths[3] and initial_widths[1] > initial_widths[3]
    assert initial_height >= 3 * table.fontMetrics().height()
    assert table.horizontalScrollBar().maximum() == 0

    table.resize(900, 320)
    settle_layout(layout_app)
    assert all(table.columnWidth(column) > width for column, width in enumerate(initial_widths))
    assert table.rowHeight(0) < initial_height

    table.replace_results((("短词", "短译", "个人库", "fixture.esp"),), "")
    settle_layout(layout_app)
    assert table.rowHeight(0) < 3 * table.fontMetrics().height()


def test_large_result_replacement_and_scrolling_only_measure_visible_rows(table, layout_app, monkeypatch):
    wrapped_document = dictionary_results._wrapped_document
    seen = []

    def observe(text, font, width):
        seen.append(text)
        return wrapped_document(text, font, width)

    monkeypatch.setattr(dictionary_results, "_wrapped_document", observe)
    table.replace_results(tuple((f"row {row}", "译文", "个人库", "fixture.esp") for row in range(40_000)), "")
    settle_layout(layout_app)
    model = table.model()
    assert model.rowCount() == 40_000
    assert "row 0" in seen
    assert "row 39000" not in seen
    assert len(seen) < 300

    seen.clear()
    far = model.index(39_000, 0)
    table.scrollTo(far, table.ScrollHint.PositionAtTop)
    settle_layout(layout_app)
    assert table.viewport().rect().intersects(table.visualRect(far))
    assert "row 39000" in seen
    assert len(seen) < 300
