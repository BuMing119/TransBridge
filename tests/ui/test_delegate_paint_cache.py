"""Repaint real viewports through scrolling, theme changes and font changes."""

import gc
import weakref

from PyQt6.QtCore import QCoreApplication, QEvent, QRect, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPalette, QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import QListWidget, QListWidgetItem, QStyle, QStyleOptionViewItem, QTableWidget, QTableWidgetItem
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from transbridge.converter.translation_entry import STAGE_HIDDEN, STAGE_TRANSLATED, TranslationEntry
from transbridge.ui.dialogue.models import STAGE_ROLE as CONTEXT_STAGE
from transbridge.ui.dialogue.table_delegate import ContextTableStageDelegate
from transbridge.ui.paratranz._strings_common import _KEY_ROLE, STAGE_ROLE
from transbridge.ui.paratranz.project_item_delegate import SUBTITLE_ROLE, SYNC_TARGET_ROLE, ProjectItemDelegate
from transbridge.ui.paratranz.string_navigation import NavItemDelegate
from transbridge.ui.paratranz.strings_table_delegate import ParaTranzStringsDelegate
from transbridge.ui.workbench import stage_row_paint
from transbridge.ui.workbench.stage_row_palette import stage_palette_for_scheme
from transbridge.ui.workbench.table_presenter import RenderSession
from transbridge.ui.workbench.translation_table import TranslationTable
from transbridge.ui.workbench.translation_table_columns import COL_CONTEXT


def _view(kind):
    if kind == "workbench":
        view = TranslationTable(on_progress=lambda *_: None, on_batch=lambda: None)
        entries = tuple(
            TranslationEntry(str(i), str(i), "Original", "", STAGE_TRANSLATED, "RACE:FULL") for i in range(90)
        )
        view.start_render(RenderSession(1, None, entries), {}, {})
    elif kind in ("context", "strings"):
        view = QTableWidget(90, 3)
        view.setItemDelegate((ContextTableStageDelegate if kind == "context" else ParaTranzStringsDelegate)(view))
        for row in range(90):
            for col in range(3):
                item = QTableWidgetItem(f"Text {row}")
                item.setData(CONTEXT_STAGE if kind == "context" else STAGE_ROLE, STAGE_TRANSLATED)
                if row % 2:
                    item.setForeground(QColor("#453890"))
                view.setItem(row, col, item)
    else:
        view = QListWidget()
        view.setItemDelegate((NavItemDelegate if kind == "navigation" else ProjectItemDelegate)(view))
        for row in range(90):
            item = QListWidgetItem(f"Original {row}", view)
            if kind == "navigation":
                item.setData(_KEY_ROLE, f"Stable key {row}")
                item.setData(STAGE_ROLE, STAGE_TRANSLATED)
            else:
                item.setData(SYNC_TARGET_ROLE, True)
                item.setData(SUBTITLE_ROLE, f"Project {row}")
    return view


@pytest.mark.parametrize("kind", ["context", "strings", "project", "navigation"])
def test_closed_view_releases_delegate_and_watch_without_cyclic_gc(layout_app, kind):
    def open_and_close():
        view = _view(kind)
        view.show()
        settle_layout(layout_app)
        delegate = view.itemDelegate()
        watched = tuple(weakref.ref(obj) for obj in (view, view.viewport(), delegate, delegate._palette_watch))
        view.close()
        return watched

    collecting = gc.isenabled()
    gc.disable()
    try:
        watched = open_and_close()
        assert all(ref() is None for ref in watched)
    finally:
        if collecting:
            gc.enable()


def test_deleting_workbench_releases_native_view_and_delegate_children(layout_app):
    table = _view("workbench")
    table.show()
    settle_layout(layout_app)
    viewport = table.viewport()
    delegate = table.itemDelegate()
    watcher = delegate._palette_watch
    destroyed = []
    for obj, name in ((table, "table"), (viewport, "viewport"), (delegate, "delegate"), (watcher, "watcher")):
        obj.destroyed.connect(lambda _obj=None, name=name: destroyed.append(name))
    table.deleteLater()
    QCoreApplication.sendPostedEvents(table, QEvent.Type.DeferredDelete)
    assert sorted(destroyed) == ["delegate", "table", "viewport", "watcher"]


@pytest.mark.parametrize("kind", ["workbench", "context", "strings", "project", "navigation"])
def test_scrolling_reuses_pens_and_updates_after_a_local_palette_change(layout_app, monkeypatch, kind):
    view = _view(kind)
    allocations = []

    def counting(constructor):
        def construct(*args):
            allocations.append(constructor.__name__)
            return constructor(*args)

        return construct

    for name in ("QPen", "QBrush"):
        monkeypatch.setattr(stage_row_paint, name, counting(getattr(stage_row_paint, name)))
    view.resize(600, 280)
    view.show()
    settle_layout(layout_app)
    delegate = view.itemDelegate()
    paint = type(delegate).paint
    paint_allocations = []
    watcher = delegate._palette_watch
    refresh = watcher.refresh
    refreshes = []

    def measured_refresh():
        refreshes.append(True)
        refresh()

    monkeypatch.setattr(watcher, "refresh", measured_refresh)

    def measured_paint(self, painter, option, index):
        before = len(allocations)
        paint(self, painter, option, index)
        paint_allocations.append(len(allocations) - before)

    monkeypatch.setattr(type(delegate), "paint", measured_paint)
    try:
        for dark in (False, True):
            base = QPalette(view.palette())
            before_theme = len(allocations)
            before_refresh = len(refreshes)
            base.setColor(QPalette.ColorRole.Base, QColor("#c1ccdf"))
            view.setPalette(base)
            base.setColor(QPalette.ColorRole.Base, QColor("#172535" if dark else "#ffffff"))
            base.setColor(QPalette.ColorRole.Mid, QColor("#e7700a" if dark else "#008080"))
            view.setPalette(base)
            assert len(allocations) == before_theme
            if not dark:
                # Normal queued preheat; dark deliberately grabs before any event-loop turn.
                QCoreApplication.sendPostedEvents(watcher, QEvent.Type.MetaCall)
            viewport = view.viewport()
            scrollbar = view.verticalScrollBar()
            assert scrollbar.maximum() > 0
            first = viewport.grab().toImage()
            precompiled = len(allocations)
            assert precompiled > before_theme
            for value in (scrollbar.maximum() // 3, scrollbar.maximum(), 0):
                scrollbar.setValue(value)
                settle_layout(layout_app)
                image = viewport.grab().toImage()
            assert len(allocations) == precompiled
            assert paint_allocations and max(paint_allocations) == 0
            assert len(refreshes) == before_refresh + 1
            if kind != "project":
                cell = view.visualRect(view.model().index(0, 0))
                scale = image.devicePixelRatio()
                assert image.pixelColor(round((cell.left() + 1) * scale), round(cell.center().y() * scale)) == (
                    stage_palette_for_scheme(dark).stages[STAGE_TRANSLATED].accent_bar
                )
                assert first.pixelColor(round((cell.left() + 1) * scale), round(cell.center().y() * scale)) == (
                    stage_palette_for_scheme(dark).stages[STAGE_TRANSLATED].accent_bar
                )
            if kind == "workbench":
                index = view.model().index(0, 0)
                previous = index.data(Qt.ItemDataRole.CheckStateRole)
                opposite = Qt.CheckState.Checked if previous != Qt.CheckState.Checked else Qt.CheckState.Unchecked
                before_check = viewport.grab(cell).toImage()
                assert view.model().setData(index, opposite, Qt.ItemDataRole.CheckStateRole)
                after_check = viewport.grab(cell).toImage()
                assert before_check != after_check
    finally:
        view.close()
        view.deleteLater()


def test_navigation_text_rows_follow_font_and_selected_disabled_palette_groups(layout_app):
    widget = QListWidget()
    delegate = NavItemDelegate(widget)
    model = QStandardItemModel()
    item = QStandardItem("Original navigation line")
    item.setData("NAVIGATION-KEY", _KEY_ROLE)
    item.setData(STAGE_HIDDEN, STAGE_ROLE)
    model.appendRow(item)
    option = QStyleOptionViewItem()
    option.widget = widget
    option.font = QFont("Microsoft YaHei", 9)
    small_height = delegate.sizeHint(option, model.index(0, 0)).height()
    option.font.setPointSize(30)
    height = delegate.sizeHint(option, model.index(0, 0)).height()
    assert height > small_height
    title_height = QFontMetrics(option.font, widget).height()
    key_height = QFontMetrics(stage_row_paint.monospace_font(option.font, smaller=True), widget).height()
    assert height >= title_height + key_height + 8
    option.rect = QRect(0, 0, 480, height)
    palette = QPalette(widget.palette())
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#b71f49"))
    palette.setColor(QPalette.ColorGroup.Active, QPalette.ColorRole.HighlightedText, QColor("#146ed9"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
    palette.setCurrentColorGroup(QPalette.ColorGroup.Active)
    option.palette = palette
    for state, expected in (
        (QStyle.StateFlag.State_Enabled, stage_palette_for_scheme(False).stages[STAGE_HIDDEN].muted_text),
        (QStyle.StateFlag.State_None, QColor("#b71f49")),
        (QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Selected, QColor("#146ed9")),
    ):
        option.state = state
        image = QImage(option.rect.size(), QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.white)
        with QPainter(image) as painter:
            delegate.paint(painter, option, model.index(0, 0))
        for first, last in ((4, title_height + 4), (height - key_height - 4, height - 4)):
            colors = {image.pixel(x, y) for y in range(first, last) for x in range(10, image.width())}
            assert expected.rgb() in colors, (state, expected.name(), [hex(c) for c in sorted(colors)[:10]])


@pytest.mark.parametrize("kind,column", [("workbench", COL_CONTEXT), ("context", 0)])
def test_field_badge_uses_current_selected_and_disabled_colors_without_changing_scheme(layout_app, kind, column):
    view = _view(kind)
    try:
        index = view.model().index(0, column)
        for selected, disabled in (("#087f63", "#a8367f"), ("#af3a1c", "#405dd7")):
            palette = QPalette(view.palette())
            palette.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
            palette.setColor(QPalette.ColorRole.HighlightedText, QColor(selected))
            palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(disabled))
            view.setPalette(palette)
            for state, expected in (
                (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_Enabled, QColor(selected)),
                (QStyle.StateFlag.State_None, QColor(disabled)),
            ):
                option = QStyleOptionViewItem()
                option.initFrom(view)
                option.widget = view
                option.font.setPointSize(20)
                option.state = state
                option.rect = QRect(0, 0, 220, 68)
                image = QImage(option.rect.size(), QImage.Format.Format_RGB32)
                image.fill(Qt.GlobalColor.white)
                with QPainter(image) as painter:
                    view.itemDelegate().paint(painter, option, index)
                assert any(
                    image.pixel(x, y) == expected.rgb()
                    for y in range(10, image.height() - 10)
                    for x in range(15, image.width() - 15)
                )
    finally:
        view.close()
        view.deleteLater()
