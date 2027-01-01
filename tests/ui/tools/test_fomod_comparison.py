"""The right-hand editor shows the actual source revision and keeps actions scoped to the selection."""

from dataclasses import replace

from PyQt6.QtGui import QPalette

from tests.ui.responsive_layout_support import apply_layout_font, settle_layout, themed_layout_app as themed_layout_app
from tests.ui.tools.smart_assistant.test_theme_migration import _snapshot
from transbridge.application.fomod.review import ReviewOptions, ReviewRow, ReviewSession
from transbridge.ui.foundation.model import ThemeScheme
from transbridge.ui.tools.fomod.review_editor import ReviewEditor


def _editor(layout_app, own_window, row, **kwargs):
    editor = own_window(ReviewEditor(None, lookup=True, images={}, read_only=False, **kwargs))
    editor.resize(315, 410)
    editor.show_rows([row], {})
    editor.show()
    settle_layout(layout_app)
    return editor


def test_history_preserves_original_for_comparison_after_confirming():
    row = ReviewRow("1", "plugin", "Weapons.esp", "Steel Sword", identity="FULL:800")
    prior = replace(row, original="Iron Sword", translation="铁剑", source="manual")
    review = ReviewSession(ReviewOptions(history=(prior,)))
    changed = review.resolve(row)
    assert changed.source == "changed" and changed.previous_original == "Iron Sword"
    review.add(changed)
    resumed = ReviewSession(review.report().resume((changed.decide("use", "钢剑"),)))
    final = resumed.resolve(row)
    assert final.source == "manual" and final.translation == "钢剑"
    assert final.previous_original == "Iron Sword" and final.candidates == ("铁剑",)


def test_comparison_highlights_only_changed_words_and_selects_the_old_translation(layout_app, own_window):
    row = ReviewRow(
        "1",
        "plugin",
        "Weapons.esp",
        "🗡 Steel Sword",
        translation="钢剑",
        source="changed",
        candidates=("铁剑",),
        previous_original="🗡 Iron Sword",
    )
    editor = _editor(layout_app, own_window, row, ai_enabled=False)
    assert editor.previous.isVisible() and editor.old_text.toPlainText() == "铁剑"
    assert editor.text.toPlainText() == "钢剑"
    assert editor.translate.isHidden()
    (removed,) = editor.previous.extraSelections()
    (added,) = editor.original.extraSelections()
    assert removed.cursor.selectedText() == "Iron" and removed.format.fontStrikeOut()
    assert added.cursor.selectedText() == "Steel" and added.format.fontUnderline()
    palette = QPalette(editor.palette())
    palette.setColor(QPalette.ColorRole.LinkVisited, palette.color(QPalette.ColorRole.Link))
    editor.original.setPalette(palette)
    settle_layout(layout_app)
    assert editor.original.extraSelections()[0].format.foreground().color() == palette.color(
        QPalette.ColorRole.LinkVisited
    )
    actions = []
    editor.action_requested.connect(lambda action, text: actions.append((action, text)))
    editor.copy_old.click()
    assert actions == [("use", "铁剑")]
    editor.set_ai_enabled(True)
    editor.show_rows([ReviewRow("2", "plugin", "Weapons.esp", "Sword")], {})
    assert editor.previous.isHidden() and editor.copy_old.isHidden()
    assert not editor.original.extraSelections()
    assert editor.translate.isVisible()


def test_large_font_narrow_editor_can_return_to_single_item_after_mixed_selection(layout_app, own_window):
    row = ReviewRow("1", "xml", "info.xml", "白色护甲", previous_original="黑色护甲", source="changed")
    editor = _editor(layout_app, own_window, row)
    apply_layout_font(editor, _snapshot(ThemeScheme.LIGHT, 1), 14)
    editor.resize(270, 350)
    editor.show_rows([row, ReviewRow("2", "plugin", "Weapons.esp", "Sword")], {})
    assert editor.actions.isHidden() and editor.translate.isHidden()
    editor.show_rows([row], {})
    settle_layout(layout_app)
    assert editor.previous.extraSelections()[0].cursor.selectedText() == "黑"
    assert editor.original.extraSelections()[0].cursor.selectedText() == "白"
    assert editor.use.isVisible() and editor.horizontalScrollBar().maximum() == 0
    assert editor.text.geometry().bottom() < editor.actions.geometry().top()
    editor.show_rows([replace(row, original="A" * 17000)], {})
    assert not editor.original.extraSelections()
