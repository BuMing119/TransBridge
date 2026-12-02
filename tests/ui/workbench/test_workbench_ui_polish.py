from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QFocusEvent, QFont, QFontMetrics, QPalette, QPixmap
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QMessageBox, QStyleOptionViewItem, QWidget

from transbridge.application.projects import (
    ParaTranzTargetSource,
    ParaTranzTargetStatus,
    ResolvedParaTranzTarget,
)
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.converter.translation_entry import (
    STAGE_CHECKED,
    STAGE_QUESTIONABLE,
    STAGE_TRANSLATED,
    STAGE_UNTRANSLATED,
    TranslationEntry,
)
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.ui import context as context_module
from transbridge.ui.foundation.adapters import ThemeView
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.foundation.theme_service import ThemePreference, ThemeService
from transbridge.ui.shell.start_translation_progress import TranslationProgressBar
from transbridge.ui.workbench.remote_target_view import RemoteTargetView
from transbridge.ui.workbench.selection_actions_bar import SelectionActionsBar
from transbridge.ui.workbench.step2 import Step2PreviewWidget
from transbridge.ui.workbench.table_presenter import RenderSession
from transbridge.ui.workbench.translation_table import (
    COL_CONTEXT,
    COL_INDEX,
    COL_KEY,
    COL_MARK,
    COL_TRANSLATION,
    TranslationTable,
)
from transbridge.ui.workbench.widget import WorkbenchWidget
from transbridge.ui.workbench.workflow_actions_view import StatisticsSummaryView
from transbridge.ui.workbench.workflow_presenter import StatisticsSummary

_APP = QApplication.instance() or QApplication([])


class _Config:
    token = ""


def _entry(index: int, stage: int, translation: str = "") -> TranslationEntry:
    return TranslationEntry(
        f"id-{index}",
        f"zzzGHLongPrefixKey_{index:05d}:0400{index:04X}",
        f"Original {index}",
        translation,
        stage,
        "RACE:FULL",
    )


def _with_theme(fn):
    original_style, original_palette = _APP.styleSheet(), QPalette(_APP.palette())
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(_APP, create_builtin_registry(), preferences)
    service.start()
    theme_view = ThemeView(service)
    try:
        fn(theme_view)
    finally:
        theme_view.close()
        service.close()
        _APP.setStyleSheet(original_style)
        _APP.setPalette(original_palette)


def test_index_column_widens_for_five_digits_and_preserves_user_resize() -> None:
    table = TranslationTable(on_progress=lambda *_: None, on_batch=lambda: None)
    try:
        assert table.columnWidth(COL_INDEX) >= 56
        table.start_logical_range(RenderSession(1, None, ()), 13317, {}, {}, {})
        expected_min = table.fontMetrics().horizontalAdvance("13317") + 24
        assert table.columnWidth(COL_INDEX) >= expected_min
        align = table.model().index(0, COL_INDEX).data(Qt.ItemDataRole.TextAlignmentRole)
        assert align & Qt.AlignmentFlag.AlignRight

        table.setColumnWidth(COL_INDEX, 91)
        table.start_logical_range(RenderSession(2, None, ()), 100000, {}, {}, {})
        assert table.columnWidth(COL_INDEX) == 91
    finally:
        table.close()


def test_summary_pills_reserve_bold_width() -> None:
    view = StatisticsSummaryView()
    try:
        summary = StatisticsSummary(total=13317, untranslated=917, needs_review=0, completed=12400)
        view.set_summary(summary)
        view.set_stage_filter(frozenset())
        all_btn = view._buttons["total"]
        bold_font = QFont(all_btn.font())
        bold_font.setBold(True)
        needed = QFontMetrics(bold_font).horizontalAdvance("全部 13317")
        assert all_btn.minimumWidth() > needed
    finally:
        view.close()


def test_delegate_distinguishes_translated_pills_middle_elides_keys_and_italicizes_empty_translation() -> None:
    def check(theme_view: ThemeView) -> None:
        table = TranslationTable(on_progress=lambda *_: None, on_batch=lambda: None, theme_view=theme_view)
        untranslated = _entry(1, STAGE_UNTRANSLATED, "")
        translated = _entry(2, STAGE_TRANSLATED, "已译文本")
        doubt = _entry(3, STAGE_QUESTIONABLE, "疑问文本")
        table.start_render(RenderSession(1, None, (untranslated, translated, doubt)), {}, {})
        delegate = table._theme_delegate

        assert (
            delegate._stage_backgrounds[str(STAGE_TRANSLATED)] != delegate._stage_backgrounds[str(STAGE_UNTRANSLATED)]
        )
        assert (
            delegate._stage_foregrounds[str(STAGE_TRANSLATED)] != delegate._stage_foregrounds[str(STAGE_UNTRANSLATED)]
        )
        assert (
            delegate._stage_backgrounds[str(STAGE_QUESTIONABLE)] != delegate._stage_backgrounds[str(STAGE_UNTRANSLATED)]
        )

        key_opt = QStyleOptionViewItem()
        delegate.initStyleOption(key_opt, table.model().index(0, COL_KEY))
        assert key_opt.textElideMode is Qt.TextElideMode.ElideMiddle

        empty_trans_opt = QStyleOptionViewItem()
        delegate.initStyleOption(empty_trans_opt, table.model().index(0, COL_TRANSLATION))
        assert empty_trans_opt.font.italic()

        filled_trans_opt = QStyleOptionViewItem()
        delegate.initStyleOption(filled_trans_opt, table.model().index(1, COL_TRANSLATION))
        assert not filled_trans_opt.font.italic()

        assert delegate._background(translated, COL_CONTEXT) == delegate._stage_backgrounds[str(STAGE_TRANSLATED)]
        table.close()

    _with_theme(check)


def test_labels_column_auto_hides_when_unlabeled_and_shows_when_labeled(monkeypatch) -> None:
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    ctx = context_module.AppContext()
    widget = Step2PreviewWidget(ctx)
    try:
        entries = [_entry(1, STAGE_UNTRANSLATED, ""), _entry(2, STAGE_TRANSLATED, "译文")]
        widget.refresh(TranslationEntryCollection(entries))
        hint = "双击编辑 · F2 行内编辑 · Ctrl+S 保存"
        assert widget._table.toolTip() == hint
        assert all(label.text() != hint for label in widget.findChildren(QLabel))
        assert widget._table.isColumnHidden(COL_MARK)

        widget._label_library = {"l1": {"name": "待校对", "color": "#ff8800"}}
        widget._entry_labels = {entries[0].id: {"l1"}}
        ctx._entry_labels = {entries[0].id: {"l1"}}
        widget._build_label_tags()
        assert not widget._table.isColumnHidden(COL_MARK)
    finally:
        widget.close()


def test_selection_actions_bar_toggles_visibility_and_dispatches_bulk_stage(monkeypatch) -> None:
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("unexpected warning dialog")),
    )
    ctx = context_module.AppContext()
    ctx._project_commands = SimpleNamespace(
        replace_entry_states=lambda *_args, **_kwargs: SimpleNamespace(is_success=True, diagnostics=())
    )
    ctx._runtime_context = object()
    monkeypatch.setattr(type(ctx), "active_version_identity", property(lambda _self: ("p1", "v1")))
    widget = Step2PreviewWidget(ctx)
    try:
        entries = [_entry(1, STAGE_UNTRANSLATED, ""), _entry(2, STAGE_UNTRANSLATED, "")]
        collection = TranslationEntryCollection(entries)
        ctx.add_slot("demo", context_module.CollectionSlot(label="Demo", collection=collection))
        widget.resize(900, 600)
        widget.show()
        _APP.processEvents()

        assert widget._selection_bar.isHidden()
        widget._table.select_rows((0, 1), select=True)
        _APP.processEvents()
        assert not widget._selection_bar.isHidden()
        assert widget._selection_bar._count_label.text() == "已选 2 条"

        widget._selection_bar._doubt_btn.click()
        _APP.processEvents()
        assert all(entry.stage == STAGE_QUESTIONABLE for entry in entries)

        widget._selection_bar._clear_btn.click()
        _APP.processEvents()
        assert widget._selection_bar.isHidden()
    finally:
        widget.close()


def test_workbench_embeds_compact_paratranz_pill_progress_bar_and_collection_badge(monkeypatch) -> None:
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    ctx = context_module.AppContext()
    target = ResolvedParaTranzTarget(
        10,
        "Vigilant",
        "https://paratranz.cn",
        1,
        ParaTranzTargetSource.PROJECT_BINDING,
        ParaTranzTargetStatus.AVAILABLE,
        1,
        "",
    )
    monkeypatch.setattr(ctx, "resolve_paratranz_target", lambda: target)
    widget = WorkbenchWidget(ctx)
    try:
        widget.resize(980, 720)
        widget.show()
        _APP.processEvents()

        assert widget._remote_target._compact is True
        assert widget._remote_target._pill_btn is not None
        assert not widget._remote_target._pill_btn.isHidden()
        assert widget._remote_target._label.isHidden()
        assert widget._remote_target._pill_label.text() == "Vigilant"
        assert widget._remote_target._pill_status is not None
        assert widget._remote_target._pill_status.isHidden()
        assert widget._remote_target._pill_dot is not None
        assert widget._remote_target._pill_dot.size() == QSize(6, 6)
        assert widget._remote_target._pill_chevron is not None
        assert widget._remote_target._pill_chevron.size() == QSize(12, 12)
        assert widget._remote_target._pill_btn.height() >= 30
        assert widget._remote_target._pill_btn.accessibleName() == "ParaTranz · Vigilant"
        assert widget._remote_target._pill_info_action is not None
        assert widget._remote_target._pill_info_action.text() == "ParaTranz · Vigilant (#10)"
        assert not widget._remote_target._pill_info_action.isEnabled()
        assert widget._project_configuration.isHidden()
        assert isinstance(widget._translation_progress, TranslationProgressBar)
        assert widget._translation_progress.height() == 4
        assert widget._translation_progress_row.isHidden()
        assert widget._collection_count_badge.isHidden()

        target = ResolvedParaTranzTarget(
            10,
            "Vigilant",
            "https://paratranz.cn",
            1,
            ParaTranzTargetSource.PROJECT_BINDING,
            ParaTranzTargetStatus.UNVERIFIED,
            1,
            "",
        )
        widget._remote_target.refresh()
        assert widget._remote_target._pill_label.full_text == "Vigilant"
        assert not widget._remote_target._pill_status.isHidden()
        assert widget._remote_target._pill_status.text() == "待验证"
        assert widget._remote_target._pill_info_action.text() == "ParaTranz · Vigilant (#10) · 待验证"

        c1 = TranslationEntryCollection([
            _entry(1, STAGE_TRANSLATED, "一"),
            _entry(2, STAGE_CHECKED, "二"),
            _entry(3, STAGE_QUESTIONABLE, "三"),
            _entry(4, STAGE_UNTRANSLATED, ""),
        ])
        c2 = TranslationEntryCollection([_entry(5, STAGE_TRANSLATED, "五")])
        ctx.add_slot("a.esm", context_module.CollectionSlot(label="a.esm", collection=c1, esp_path="a.esm"))
        ctx.add_slot("b.esm", context_module.CollectionSlot(label="b.esm", collection=c2, esp_path="b.esm"))
        _APP.processEvents()

        assert not widget._collection_count_badge.isHidden()
        assert widget._collection_count_badge.text() == "2/2"
        assert not widget._translation_progress_row.isHidden()
        assert widget._translation_progress._counts == (1, 1, 0, 0)
        assert widget._translation_progress_label.text() == "100.0%"

        ctx.activate_slot("a.esm")
        _APP.processEvents()
        assert widget._collection_count_badge.text() == "1/2"
        assert widget._translation_progress._counts == (4, 2, 1, 1)
        assert widget._translation_progress_label.text() == "50.0%"
        assert "已校对 1 条" in widget._translation_progress.toolTip()
    finally:
        widget.close()


def test_elided_combo_box_paints_cleanly_offscreen() -> None:
    combo = ElidedComboBox()
    combo.addItems(["默认", "润色版"])
    combo.resize(160, 32)
    pixmap = QPixmap(combo.size())
    combo.render(pixmap)
    assert not pixmap.isNull()
    combo.close()


def test_selection_actions_bar_emits_expected_signals() -> None:
    bar = SelectionActionsBar()
    stages: list[int] = []
    ai_calls: list[bool] = []
    cleared: list[bool] = []
    bar.stage_requested.connect(stages.append)
    bar.ai_requested.connect(lambda: ai_calls.append(True))
    bar.clear_selection_requested.connect(lambda: cleared.append(True))
    bar.update_selection(3, ai_enabled=True, edit_enabled=True)
    bar._ai_btn.click()
    bar._translated_btn.click()
    bar._doubt_btn.click()
    bar._clear_btn.click()
    assert ai_calls == [True]
    assert stages == [STAGE_TRANSLATED, STAGE_QUESTIONABLE]
    assert cleared == [True]
    bar.close()


def test_compact_remote_target_selector_renders_semantic_dot_elides_long_name_and_tracks_keyboard_focus(
    monkeypatch,
) -> None:
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    original_style, original_palette = _APP.styleSheet(), QPalette(_APP.palette())
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(_APP, create_builtin_registry(), preferences)
    service.start()
    ctx = context_module.AppContext()
    target = ResolvedParaTranzTarget(
        10,
        "Vigilant",
        "https://paratranz.cn",
        1,
        ParaTranzTargetSource.PROJECT_BINDING,
        ParaTranzTargetStatus.AVAILABLE,
        1,
        "",
    )
    monkeypatch.setattr(ctx, "resolve_paratranz_target", lambda: target)
    host = QWidget()
    host.resize(640, 48)
    row = QHBoxLayout(host)
    row.addStretch(1)
    view = RemoteTargetView(ctx, host, compact=True)
    row.addWidget(view, 0)
    try:
        host.show()
        _APP.processEvents()
        dot = view._pill_dot
        btn = view._pill_btn
        assert dot is not None and btn is not None and view._pill_label is not None and view._pill_status is not None

        def grab_dot_center():
            _APP.processEvents()
            image = dot.grab().toImage()
            return image.pixelColor(image.width() // 2, image.height() // 2)

        def expected(role: QPalette.ColorRole):
            return service.snapshot().palette.color(role)

        assert grab_dot_center() == expected(QPalette.ColorRole.LinkVisited)
        assert grab_dot_center() != expected(QPalette.ColorRole.Text)

        target = ResolvedParaTranzTarget(
            10,
            "Vigilant",
            "https://paratranz.cn",
            1,
            ParaTranzTargetSource.PROJECT_BINDING,
            ParaTranzTargetStatus.UNVERIFIED,
            1,
            "",
        )
        view.refresh()
        assert grab_dot_center() == expected(QPalette.ColorRole.Link)

        target = ResolvedParaTranzTarget(
            None,
            None,
            "https://paratranz.cn",
            1,
            ParaTranzTargetSource.UNBOUND,
            ParaTranzTargetStatus.UNBOUND,
            1,
            "",
        )
        view.refresh()
        _APP.processEvents()
        assert view._pill_label.text() == "未绑定 ParaTranz"
        assert grab_dot_center() == expected(QPalette.ColorRole.Dark)

        long_name = "上古卷轴5模组：Vicn四部曲 当前汉化项目名称非常非常长需要自动省略"
        target = ResolvedParaTranzTarget(
            10,
            long_name,
            "https://paratranz.cn",
            1,
            ParaTranzTargetSource.PROJECT_BINDING,
            ParaTranzTargetStatus.ACCOUNT_MISMATCH,
            1,
            "登录账号已变化",
        )
        view.refresh()
        _APP.processEvents()
        assert grab_dot_center() == expected(QPalette.ColorRole.BrightText)
        assert view._pill_label.full_text == long_name
        assert "…" in view._pill_label.text()
        assert not view._pill_status.isHidden()
        assert view._pill_status.text() == "账号不一致"
        assert btn.rect().contains(view._pill_status.geometry())

        # Light -> Dark theme switch updates the rendered dot color and preserves valid stylesheet
        dark_result = service.set_preference(ThemePreference(ThemeMode.DARK, DEFAULT_THEME_ID), persist=False)
        assert dark_result.snapshot is not None
        assert grab_dot_center() == dark_result.snapshot.palette.color(QPalette.ColorRole.BrightText)

        # Keyboard focus only activates on Tab/Backtab/Shortcut focus, not mouse click
        btn.focusInEvent(QFocusEvent(QFocusEvent.Type.FocusIn, Qt.FocusReason.MouseFocusReason))
        assert not bool(btn.property("tbKeyboardFocus"))
        btn.focusInEvent(QFocusEvent(QFocusEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))
        assert bool(btn.property("tbKeyboardFocus"))
        btn.focusOutEvent(QFocusEvent(QFocusEvent.Type.FocusOut, Qt.FocusReason.ActiveWindowFocusReason))
        assert not bool(btn.property("tbKeyboardFocus"))
    finally:
        host.close()
        service.close()
        _APP.setStyleSheet(original_style)
        _APP.setPalette(original_palette)
