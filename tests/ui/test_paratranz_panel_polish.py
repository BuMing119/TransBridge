"""Regression tests for the three-stage ParaTranz panel UI polish."""

from __future__ import annotations

import importlib
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QFrame, QLabel, QMenu, QStyleOptionViewItem, QTableWidget
import pytest

from tests.ui.responsive_layout_support import settle_layout
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.converter.translation_entry import (
    STAGE_CHECKED,
    STAGE_HIDDEN,
    STAGE_LOCKED,
    STAGE_QUESTIONABLE,
    STAGE_REVIEWED,
    STAGE_TRANSLATED,
)
from transbridge.ui.foundation.adapters import DomainBrushes
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.components.translation_progress_legend import TranslationProgressLegend
from transbridge.ui.foundation.theme_service import ThemePreference, ThemeService
from transbridge.ui.paratranz import (
    export_tab,
    files_tab,
    history_tab,
    issues_tab,
    members_tab,
    overview_tab,
    string_detail_dialog,
    strings_tab,
    terms_tab,
)
from transbridge.ui.paratranz._strings_common import (
    COL_FILE,
    COL_KEY,
    COL_ORIGINAL,
    COL_TRANSLATION,
    COL_UPDATED,
    COL_USER,
    EMPTY_TRANSLATION_ROLE,
)
from transbridge.ui.paratranz.navigation import ParaTranzNavigation
from transbridge.ui.paratranz.project_item_delegate import SUBTITLE_ROLE, SYNC_TARGET_ROLE, ProjectItemDelegate
from transbridge.ui.paratranz.project_panel import ProjectListPanel
from transbridge.ui.paratranz.widget import ParaTranzWidget
from transbridge.ui.workbench.stage_row_palette import stage_palette_for_scheme


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class _Context(QObject):
    paratranz_permissions_changed = pyqtSignal()
    project_selected = pyqtSignal(object)
    config_changed = pyqtSignal(object)
    project_list_changed = pyqtSignal()
    paratranz_binding_changed = pyqtSignal(object)
    project_installed = pyqtSignal()

    def __init__(self, *, bound_project_id: int | None = None):
        super().__init__()
        self.config = SimpleNamespace(token="fixture-token", user_id=7, base_url="https://paratranz.cn")
        self.current_project = None
        self.current_user = {"id": 7}
        self.mine_project_ids = set()
        self.active_project_id = "local-project"
        self.bound_project_id = bound_project_id

    def select(self, project):
        self.current_project = project
        self.project_selected.emit(project)

    def resolve_paratranz_target(self, *, explicit_project_id=None):
        if self.bound_project_id is None and explicit_project_id is None:
            return SimpleNamespace(project_id=None, project_name=None, status="unbound")
        from transbridge.application.projects import ParaTranzTargetStatus

        pid = explicit_project_id if explicit_project_id is not None else self.bound_project_id
        return SimpleNamespace(project_id=pid, project_name="Bound Cloud", status=ParaTranzTargetStatus.AVAILABLE)

    @staticmethod
    def is_admin():
        return True

    @staticmethod
    def is_member():
        return True

    @staticmethod
    def paratranz_member_permission():
        return 3

    @staticmethod
    def update_paratranz_members(_pid, _members):
        pass


class _Worker(QObject):
    result = pyqtSignal(object)
    error = pyqtSignal(str)
    exception = pyqtSignal(object)
    finished = pyqtSignal()

    def __init__(self, fn, **_kwargs):
        super().__init__()
        self.fn = fn

    def start(self):
        pass

    def complete(self):
        self.result.emit(self.fn())


@pytest.fixture
def patch_workers(monkeypatch):
    for module_name in (
        "project_panel",
        "overview_tab",
        "files_tab",
        "strings_tab",
        "terms_tab",
        "members_tab",
        "history_tab",
        "contribution_tab",
        "export_tab",
        "issues_tab",
    ):
        monkeypatch.setattr(importlib.import_module(f"transbridge.ui.paratranz.{module_name}"), "ApiWorker", _Worker)


def test_stage1_tables_hide_row_numbers_and_apply_unified_chrome(qapp, patch_workers):
    ctx = _Context()
    root = ParaTranzWidget(ctx)
    root.resize(1100, 720)
    root.show()
    qapp.processEvents()
    try:
        tables = root.findChildren(QTableWidget)
        assert len(tables) >= 7
        for table in tables:
            assert table.property("tbComponentKind") == "table"
            assert not table.alternatingRowColors()
            assert table.verticalHeader().isHidden()
    finally:
        root.close()
        root.deleteLater()
        qapp.processEvents()


def test_stage1_strings_and_history_allocate_majority_width_to_content_columns(qapp, patch_workers):
    ctx = _Context()
    strings = strings_tab.StringsTab(ctx)
    history = history_tab.HistoryTab(ctx)
    for tab in (strings, history):
        tab.resize(960, 600)
        tab.show()
    qapp.processEvents()
    try:
        s_content = strings._table.columnWidth(1) + strings._table.columnWidth(2)
        assert s_content > strings._table.width() * 0.42
        h_content = history._hist_table.columnWidth(5) + history._hist_table.columnWidth(6)
        assert h_content > history._hist_table.width() * 0.42
    finally:
        for tab in (strings, history):
            tab.close()
            tab.deleteLater()
        qapp.processEvents()


def test_stage1_export_tab_formats_metadata_and_keeps_refresh_compact(qapp, patch_workers):
    ctx = _Context()
    tab = export_tab.ExportTab(ctx)
    tab.resize(820, 520)
    tab.show()
    qapp.processEvents()
    try:
        ctx.select({"id": 5, "name": "Demo"})
        tab._workers[-1].result.emit({
            "createdAt": "2026-12-02T14:00:59Z",
            "total": 100,
            "translated": 80,
            "reviewed": 40,
            "duration": 15691,
        })
        assert tab._lbl_time.text() == "2026-12-02 14:00:59"
        assert tab._lbl_duration.text() == "15.7 秒"
        assert tab._refresh_btn.width() < 200
        assert tab._download_btn.property("tbSemanticState") == "primary"
    finally:
        tab.close()
        tab.deleteLater()
        qapp.processEvents()


def test_stage1_history_localizes_operations_and_issues_separates_close_button(qapp, patch_workers):
    ctx = _Context()
    hist = history_tab.HistoryTab(ctx)
    issues = issues_tab.IssuesTab(ctx)
    for tab in (hist, issues):
        tab.resize(880, 560)
        tab.show()
    qapp.processEvents()
    try:
        hist._on_history_loaded([
            {
                "createdAt": "2026-12-02T13:21:13Z",
                "user": {"nickname": "Tester"},
                "operation": "edit",
                "target": {"key": "k1"},
                "field": "translation",
                "from": "old",
                "to": "new",
            }
        ])
        assert hist._hist_table.item(0, 0).text() == "2026-12-02 13:21:13"
        assert hist._hist_table.item(0, 2).text() == "编辑"
        assert hist._hist_table.item(0, 4).text() == "译文"

        assert issues._close_btn.geometry().top() < issues._content_view.geometry().top()
        assert issues._close_btn.geometry().bottom() < issues._reply_btn.geometry().top()
    finally:
        for tab in (hist, issues):
            tab.close()
            tab.deleteLater()
        qapp.processEvents()


def test_stage2_navigation_sync_badge_and_strings_bottom_paging(qapp, patch_workers):
    nav = ParaTranzNavigation()
    nav.set_project({"id": 7, "name": "Demo"}, is_sync_target=True)
    assert not nav.sync_status_badge.isHidden()
    nav.set_project({"id": 8, "name": "Other"}, is_sync_target=False)
    assert nav.sync_status_badge.isHidden()
    nav.close()
    nav.deleteLater()

    ctx = _Context()
    tab = strings_tab.StringsTab(ctx)
    tab.resize(840, 560)
    tab.show()
    qapp.processEvents()
    try:
        ctx.select({"id": 7, "name": "Demo"})
        rows = [{"id": i, "key": f"k{i}", "original": "a", "translation": "b", "stage": 1} for i in range(50)]
        tab._workers[-1].result.emit(rows)
        assert not tab._prev_btn.isEnabled()
        assert tab._next_btn.isEnabled()
        assert tab._pager.geometry().top() > tab._table.geometry().bottom()

        tab._page_spin.setValue(8)
        QTest.mouseClick(tab._next_btn, Qt.MouseButton.LeftButton)
        assert tab._page_spin.value() == 2
        assert tab._active_query["page"] == 2
        tab._workers[-1].result.emit(rows[:5])
        assert tab._prev_btn.isEnabled()
        assert not tab._next_btn.isEnabled()

        tab._page_spin.setValue(1)
        QTest.mouseClick(tab._prev_btn, Qt.MouseButton.LeftButton)
        assert tab._page_spin.value() == 1
        assert tab._active_query["page"] == 1

        tab._page_spin.setValue(8)
        tab._query_btn.click()
        assert tab._active_query["page"] == 8

        assert not hasattr(tab._pager, "page_size_combo")
        assert not any("每页" in label.text() for label in tab._pager.findChildren(QLabel))

        # Typing page number + Return or clicking 跳转 executes page navigation.
        tab._page_spin.setFocus()
        tab._page_spin.selectAll()
        QTest.keyClicks(tab._page_spin, "9")
        QTest.keyClick(tab._page_spin, Qt.Key.Key_Return)
        qapp.processEvents()
        assert tab._active_query["page"] == 9
        tab._workers[-1].result.emit({"results": rows, "pageCount": 12, "rowCount": 560})
        assert tab._query_status.text() == "第 9 / 12 页 · 共 560 条"
        assert tab._page_spin.maximum() == 12

        tab._page_spin.setValue(12)
        QTest.mouseClick(tab._jump_btn, Qt.MouseButton.LeftButton)
        assert tab._active_query["page"] == 12
        tab._workers[-1].result.emit({"results": rows, "pageCount": 12, "rowCount": 560})
        assert not tab._next_btn.isEnabled()
    finally:
        tab.close()
        tab.deleteLater()
        qapp.processEvents()


def test_stage2_terms_page_jump_preserves_stable_pager_positions(qapp, patch_workers):
    ctx = _Context()
    tab = terms_tab.TermsTab(ctx)
    tab.resize(840, 560)
    tab.show()
    qapp.processEvents()
    try:
        ctx.select({"id": 7, "name": "Demo"})
        tab._workers[-1].result.emit({"data": [{"id": 1, "term": "a", "translation": "b"}], "rowCount": 250})
        assert tab._page_spin.maximum() == 5
        assert tab._jump_btn.isEnabled()
        tab._page_spin.setValue(3)
        QTest.mouseClick(tab._jump_btn, Qt.MouseButton.LeftButton)
        assert tab._page == 3
    finally:
        tab.close()
        tab.deleteLater()
        qapp.processEvents()


def test_stage3_project_panel_delegate_and_sync_target_badge(qapp, patch_workers):
    ctx = _Context(bound_project_id=2)
    panel = ProjectListPanel(ctx)
    panel.resize(240, 560)
    panel.show()
    qapp.processEvents()
    try:
        assert panel._list.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        assert isinstance(panel._list.itemDelegate(), ProjectItemDelegate)
        panel._on_projects_loaded([
            {"id": 1, "name": "Alpha", "source": "en", "dest": "zh-CN", "members": 3},
            {"id": 2, "name": "Beta Long Project Name", "source": "en", "dest": "zh-CN", "members": 5},
        ])
        assert panel._list.item(0).text() == "Alpha"
        assert panel._list.item(0).data(SYNC_TARGET_ROLE) is False
        assert panel._list.item(1).data(SYNC_TARGET_ROLE) is True
        assert "en → zh-CN" in panel._list.item(1).data(SUBTITLE_ROLE)

        ctx.bound_project_id = 1
        panel.refresh_binding_state()
        assert panel._list.item(0).data(SYNC_TARGET_ROLE) is True
        assert panel._list.item(1).data(SYNC_TARGET_ROLE) is False
    finally:
        panel.close()
        panel.deleteLater()
        qapp.processEvents()


def test_stage3_overview_segmented_progress_and_kpi_tiles(qapp, patch_workers):
    ctx = _Context()
    tab = overview_tab.OverviewTab(ctx)
    tab.resize(860, 560)
    tab.show()
    qapp.processEvents()
    try:
        ctx.select({"id": 9, "name": "Skyrim Mod", "privacy": 0, "members": 4})
        tab._workers[-1].result.emit([{"total": 100, "translated": 80, "disputed": 5, "checked": 40, "reviewed": 40}])
        assert tab._stat_labels["total"].text() == "100"
        assert tab._stat_pct_labels["total"].text() == "100%"
        assert tab._stat_labels["translated"].text() == "80"
        assert tab._stat_pct_labels["translated"].text() == "80%"
        assert tab._prog_bar._counts == (100, 80, 40, 5)
        assert "80%" in tab._prog_summary_lbl.full_text
        assert tab.findChild(TranslationProgressLegend) is not None
        ys = {tab._stat_labels[k].mapTo(tab, tab._stat_labels[k].rect().topLeft()).y() for k in tab._stat_labels}
        assert len(ys) == 1
    finally:
        tab.close()
        tab.deleteLater()
        qapp.processEvents()


def test_stage3_terms_search_and_double_click_edit(qapp, patch_workers, monkeypatch):
    ctx = _Context()
    calls = []

    def list_terms(project_id, **kwargs):
        calls.append((project_id, kwargs))
        return {"data": [{"id": 11, "term": "Dragon", "translation": "巨龙"}], "rowCount": 150}

    monkeypatch.setattr(terms_tab, "ParatranzTermsAPI", lambda **_kw: SimpleNamespace(list_terms=list_terms))
    tab = terms_tab.TermsTab(ctx)
    tab.resize(820, 520)
    tab.show()
    qapp.processEvents()
    try:
        ctx.select({"id": 7, "name": "Demo"})
        tab._workers[-1].complete()
        assert calls[-1] == (7, {"page": 1, "page_size": 50})

        tab._search_input.setText("Dragon")
        tab._next_btn.click()
        tab._workers[-1].complete()
        assert calls[-1] == (7, {"page": 2, "page_size": 50})

        QTest.keyClick(tab._search_input, Qt.Key.Key_Return)
        tab._workers[-1].complete()
        assert calls[-1] == (7, {"page": 1, "page_size": 50, "text": "Dragon"})

        tab._search_input.setText("Book")
        tab._next_btn.click()
        tab._workers[-1].complete()
        assert calls[-1] == (7, {"page": 2, "page_size": 50, "text": "Dragon"})

        tab._search_input.clear()
        tab._workers[-1].complete()
        assert calls[-1] == (7, {"page": 1, "page_size": 50})

        opened = []

        class _Dialog:
            def __init__(self, term=None, parent=None):
                opened.append(term)

            def exec(self):
                return QDialog.DialogCode.Rejected

        monkeypatch.setattr(terms_tab, "TermFormDialog", _Dialog)
        tab._table.selectRow(0)
        tab._table.itemDoubleClicked.emit(tab._table.item(0, 0))
        assert len(opened) == 1
        assert opened[0]["term"] == "Dragon"
    finally:
        tab.close()
        tab.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("file_list_in_flight", [False, True])
def test_stage3_files_double_click_navigates_to_strings_filtered_by_file(qapp, patch_workers, file_list_in_flight):
    ctx = _Context()
    root = ParaTranzWidget(ctx)
    root.resize(1100, 720)
    root.show()
    qapp.processEvents()
    try:
        ctx.select({"id": 7, "name": "Demo"})
        strings = root._strings
        file_list, old_query = strings._workers
        stale_files = [{"id": 101, "name": "Books.json"}]
        if not file_list_in_flight:
            file_list.result.emit(stale_files)
            file_list.finished.emit()
        strings._page_spin.setValue(8)
        root._files._on_files_loaded([
            {"id": 101, "name": "Books.json", "total": 10, "translated": 5},
            {"id": 102, "name": "Items.json", "total": 20, "translated": 10},
        ])
        root._tabs.setCurrentWidget(root._files)
        root._files._table.selectRow(1)
        root._files._table.itemDoubleClicked.emit(root._files._table.item(1, 0))
        assert root._tabs.currentWidget() is strings
        assert strings._active_query["file_id"] == 102
        assert strings._active_query["page"] == 1
        filtered_query = strings._workers[-1]
        if file_list_in_flight:
            file_list.result.emit(stale_files)
        filtered_query.result.emit([{"key": "item"}])
        old_query.result.emit([{"key": "book"}])
        assert strings._file_combo.currentData() == 102
        assert strings._file_combo.currentText() == "Items.json"
        assert strings._table.item(0, 0).text() == "item"
    finally:
        root.close()
        root.deleteLater()
        qapp.processEvents()


def test_empty_state_card_does_not_clip_and_navigation_hides_without_project(qapp, patch_workers):
    original_style, original_palette = qapp.styleSheet(), QPalette(qapp.palette())
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(qapp, create_builtin_registry(), preferences)
    service.start()
    ctx = _Context()
    root = ParaTranzWidget(ctx)
    try:
        root.resize(1100, 720)
        root.show()
        qapp.processEvents()

        assert root._navigation.isHidden()
        assert root._empty_title.isVisible()
        assert root._empty_message.isVisible()
        assert root._empty_card.rect().contains(root._empty_message.geometry())
        assert root._empty_message.height() >= root._empty_message.heightForWidth(root._empty_message.width())

        ctx.select({"id": 7, "name": "Demo"})
        qapp.processEvents()
        assert not root._navigation.isHidden()

        service.set_preference(ThemePreference(ThemeMode.DARK, DEFAULT_THEME_ID), persist=False)
        ctx.select(None)
        qapp.processEvents()
        assert root._navigation.isHidden()
        assert root._empty_card.rect().contains(root._empty_message.geometry())
        assert root._empty_message.height() >= root._empty_message.heightForWidth(root._empty_message.width())
    finally:
        root.close()
        root.deleteLater()
        service.close()
        qapp.setStyleSheet(original_style)
        qapp.setPalette(original_palette)
        qapp.processEvents()


def test_project_list_delegate_height_selected_contrast_and_equal_toolbar(qapp, patch_workers):
    original_style, original_palette = qapp.styleSheet(), QPalette(qapp.palette())
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(qapp, create_builtin_registry(), preferences)
    started = service.start()
    assert started.snapshot is not None
    ctx = _Context(bound_project_id=2)
    panel = ProjectListPanel(ctx)
    try:
        panel.resize(240, 560)
        panel.show()
        panel._on_projects_loaded([
            {"id": 1, "name": "上古卷轴5模组测试项目", "source": "en", "dest": "zh-CN", "members": 3},
            {"id": 2, "name": "Beta Long Project Name", "source": "en", "dest": "zh-CN", "members": 5},
        ])
        panel._list.setCurrentRow(0)
        qapp.processEvents()

        assert abs(panel._refresh_btn.width() - panel._new_btn.width()) <= 2
        hint = panel._delegate.sizeHint(QStyleOptionViewItem(), panel._list.model().index(0, 0))
        assert hint.height() >= 54

        rect = panel._list.visualItemRect(panel._list.item(0))
        img = panel._list.viewport().grab().toImage()
        scale = img.devicePixelRatio()
        accent_pixel = img.pixelColor(round((rect.left() + 3) * scale), round(rect.center().y() * scale))
        assert accent_pixel == started.snapshot.palette.color(QPalette.ColorRole.Link)

        # Ensure selected title does not draw pure white (#FFFFFF) over the light selection fill.
        has_white_text = any(
            img.pixelColor(x, y) == QColor("#FFFFFF")
            for x in range(round((rect.left() + 10) * scale), round((rect.right() - 10) * scale))
            for y in range(round((rect.top() + 8) * scale), round((rect.top() + 24) * scale))
        )
        assert not has_white_text
    finally:
        panel.close()
        panel.deleteLater()
        service.close()
        qapp.setStyleSheet(original_style)
        qapp.setPalette(original_palette)
        qapp.processEvents()


def test_paratranz_header_card_and_flat_tab_host(qapp, patch_workers):
    ctx = _Context()
    root = ParaTranzWidget(ctx)
    try:
        assert root._navigation.property("tbParaTranzHeaderCard") is True
        assert root._tabs.property("tbParaTranzContentHost") is True
        assert root._tabs.property("tbComponentKind") is None
        for table in (
            root._files._table,
            root._strings._table,
            root._terms._table,
            root._members._table,
            root._history._hist_table,
            root._history._rev_table,
            root._contribution._table,
        ):
            parent = table.parentWidget()
            assert isinstance(parent, QFrame) and parent.objectName() == "tbTableSurface"
    finally:
        root.close()
        root.deleteLater()
        qapp.processEvents()


def test_conditional_selection_bars_show_on_selection_and_clear(qapp, patch_workers):
    ctx = _Context()
    ctx.select({"id": 7, "name": "Demo", "uid": 7})

    strings = strings_tab.StringsTab(ctx)
    files = files_tab.FilesTab(ctx)
    terms = terms_tab.TermsTab(ctx)
    members = members_tab.MembersTab(ctx)
    try:
        for widget in (strings, files, terms, members):
            widget.resize(860, 480)
            widget.show()
        strings._on_strings_loaded([{"id": 1, "key": "k1", "original": "Hi", "translation": "你好", "stage": 1}])
        files._on_files_loaded([{"id": 10, "name": "a.json", "total": 5, "translated": 3}])
        terms._on_loaded([{"id": 20, "term": "Dragon", "translation": "巨龙"}], 1)
        members._fill_table([{"id": 30, "permission": 3, "user": {"nickname": "Tester", "username": "t"}}])
        qapp.processEvents()

        for widget in (strings, files, terms, members):
            assert widget._selection_bar.isHidden()
            widget._table.selectRow(0)
            qapp.processEvents()
            assert not widget._selection_bar.isHidden()
            widget._selection_bar.clear_btn.click()
            qapp.processEvents()
            assert widget._selection_bar.isHidden()
    finally:
        for widget in (strings, files, terms, members):
            widget.close()
            widget.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("kind", ["strings", "files", "terms"])
def test_selection_footer_keeps_table_toolbar_and_pager_anchored(kind, qapp, patch_workers, own_window):
    ctx = _Context()
    tab_type = {"strings": strings_tab.StringsTab, "files": files_tab.FilesTab, "terms": terms_tab.TermsTab}[kind]
    tab = own_window(tab_type(ctx))
    tab.setStyleSheet("QPushButton, QToolButton, QLabel { font-size: 14pt; }")
    tab.resize(500, 600)
    tab.show()
    ctx.select({"id": 7, "name": "Demo"})
    if kind == "strings":
        rows = [{"id": i, "key": f"k{i}", "original": "Hi", "translation": "你好", "stage": 1} for i in range(50)]
        tab._workers[-1].result.emit(rows)
        toolbar = (tab._file_combo, tab._stage_combo, tab._query_btn)
    elif kind == "files":
        tab._workers[-1].result.emit([{"id": 10, "name": "a.json", "total": 5, "translated": 3}])
        toolbar = (tab._refresh_btn, tab._upload_btn)
    else:
        rows = [{"id": 20, "term": "Dragon", "translation": "巨龙"}]
        tab._workers[-1].result.emit({"data": rows, "rowCount": 100})
        toolbar = (tab._refresh_btn, tab._search_input)
    if kind != "files":
        toolbar += (tab._prev_btn, tab._next_btn, tab._page_spin, tab._jump_btn)

    def geometry():
        settle_layout(qapp)
        table = tab._table
        header = table.horizontalHeader()
        return (
            header.mapTo(tab, QPoint()),
            table.viewport().mapTo(tab, table.visualRect(table.model().index(0, 0)).topLeft()),
            table.height(),
            tuple((control.mapTo(tab, QPoint()), control.size()) for control in toolbar),
        )

    idle = geometry()
    for _ in range(2):
        tab._table.selectRow(0)
        assert geometry() == idle
        assert tab._selection_bar.isVisible()
        assert tab._selection_bar.count_label.text().startswith("已选 1")
        tab._selection_bar.clear_btn.click()
        assert geometry() == idle
        assert tab._selection_bar.isHidden()

    if kind != "files":
        tab._table.selectRow(0)
        assert tab._next_btn.isVisible() and tab._next_btn.isEnabled()
        QTest.mouseClick(tab._next_btn, Qt.MouseButton.LeftButton)
        if kind == "strings":
            assert tab._active_query["page"] == 2
            tab._workers[-1].result.emit(rows[:5])
        else:
            assert tab._page == 2
            tab._workers[-1].result.emit({"data": rows, "rowCount": 100})
        assert geometry() == idle
    tab.close()


def test_strings_header_menu_releases_actions_after_selection_and_dismissal(qapp):
    tab = strings_tab.StringsTab(_Context())
    table = tab._table
    header = table.horizontalHeader()
    tab.show()
    checked_on_open = []

    def press_menu_key(key):
        menu = qapp.activePopupWidget()
        if isinstance(menu, QMenu):
            file_action = menu.actions()[0]
            checked_on_open.append(file_action.isChecked())
            menu.setActiveAction(file_action)
            QTest.keyClick(menu, key)

    try:
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Escape):
            QTimer.singleShot(0, lambda key=key: press_menu_key(key))
            header.customContextMenuRequested.emit(header.rect().center())
            qapp.processEvents()
            qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            assert table.isColumnHidden(COL_FILE)
            assert tab._user_column_overrides == {COL_FILE: False}
            assert not table.findChildren(QMenu)
        assert checked_on_open == [True, False]
    finally:
        tab.close()
        tab.deleteLater()


def test_strings_tab_workbench_alignment_stage_colors_and_columns(qapp, patch_workers):
    original_style, original_palette = qapp.styleSheet(), QPalette(qapp.palette())
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(qapp, create_builtin_registry(), preferences)
    started = service.start()
    assert started.snapshot is not None
    ctx = _Context()
    long_original = "Original text " + ("alpha " * 25)
    long_translation = "译文内容 " + ("测试 " * 35)
    tab = strings_tab.StringsTab(ctx, domain_brushes=DomainBrushes(started.snapshot))
    try:
        tab.resize(900, 480)
        tab.show()
        ctx.select({"id": 7, "name": "Demo", "uid": 7})
        tab._on_strings_loaded([
            {
                "id": 1,
                "key": "k.trans",
                "original": long_original,
                "translation": long_translation,
                "stage": STAGE_TRANSLATED,
            },
            {"id": 2, "key": "k.empty", "original": "Untranslated", "translation": "", "stage": 0},
            {"id": 3, "key": "k.doubt", "original": "Doubt", "translation": "疑问", "stage": STAGE_QUESTIONABLE},
            {"id": 4, "key": "k.check", "original": "Check", "translation": "检查", "stage": STAGE_CHECKED},
            {"id": 5, "key": "k.rev", "original": "Review", "translation": "审核", "stage": STAGE_REVIEWED},
            {"id": 6, "key": "k.lock", "original": "Lock", "translation": "锁定", "stage": STAGE_LOCKED},
            {"id": 7, "key": "k.hide", "original": "Hide", "translation": "隐藏", "stage": STAGE_HIDDEN},
        ])
        qapp.processEvents()

        headers = [tab._table.horizontalHeaderItem(c).text() for c in range(tab._table.columnCount())]
        assert headers == ["键名", "原文", "译文", "所属文件", "操作者", "更新时间"]
        assert tab._table.item(0, COL_ORIGINAL).text() == long_original
        assert tab._table.item(0, COL_TRANSLATION).text() == long_translation
        assert tab._table.item(1, COL_TRANSLATION).text() == "（无译文）"
        assert tab._table.item(1, COL_TRANSLATION).data(EMPTY_TRANSLATION_ROLE) is True

        # Single-file query auto-hides 所属文件 column unless manually overridden.
        assert not tab._table.isColumnHidden(COL_FILE)
        tab._loaded_query = {"file_id": 99, "stage": None, "page": 1, "page_size": 50}
        tab._sync_file_column_visibility()
        assert tab._table.isColumnHidden(COL_FILE)

        # User override preserves visibility even on single-file query.
        tab._user_column_overrides[COL_FILE] = True
        tab._table.setColumnHidden(COL_FILE, False)
        tab._sync_file_column_visibility()
        assert not tab._table.isColumnHidden(COL_FILE)

        # Verify Light-mode 7-stage row background & 3px left accent bar (including while selected).
        light_palette = stage_palette_for_scheme(False)
        img = tab._table.viewport().grab().toImage()
        scale = img.devicePixelRatio()
        rect_rev = tab._table.visualItemRect(tab._table.item(4, COL_KEY))
        assert img.pixelColor(round((rect_rev.left() + 1) * scale), round(rect_rev.center().y() * scale)) == (
            light_palette.stages[STAGE_REVIEWED].accent_bar
        )
        assert img.pixelColor(round((rect_rev.right() - 4) * scale), round(rect_rev.center().y() * scale)) == (
            light_palette.stages[STAGE_REVIEWED].row_background
        )

        # Accent bar stays visible when row is selected.
        tab._table.selectRow(5)
        qapp.processEvents()
        img_sel = tab._table.viewport().grab().toImage()
        rect_lock = tab._table.visualItemRect(tab._table.item(5, COL_KEY))
        assert img_sel.pixelColor(round((rect_lock.left() + 1) * scale), round(rect_lock.center().y() * scale)) == (
            light_palette.stages[STAGE_LOCKED].accent_bar
        )

        # Dark-mode switch updates stage tint & accent bar via delegate.
        dark_pref = service.set_preference(ThemePreference(ThemeMode.DARK, DEFAULT_THEME_ID), persist=False)
        assert dark_pref.snapshot is not None
        tab.apply_domain_brushes(DomainBrushes(dark_pref.snapshot))
        qapp.processEvents()
        dark_palette = stage_palette_for_scheme(True)
        img_dark = tab._table.viewport().grab().toImage()
        rect_trans = tab._table.visualItemRect(tab._table.item(0, COL_KEY))
        assert img_dark.pixelColor(round((rect_trans.left() + 1) * scale), round(rect_trans.center().y() * scale)) == (
            dark_palette.stages[STAGE_TRANSLATED].accent_bar
        )
        assert img_dark.pixelColor(round((rect_trans.right() - 4) * scale), round(rect_trans.center().y() * scale)) == (
            dark_palette.stages[STAGE_TRANSLATED].row_background
        )

        # Verify column constants match table columns.
        assert (COL_KEY, COL_ORIGINAL, COL_TRANSLATION, COL_FILE, COL_USER, COL_UPDATED) == (0, 1, 2, 3, 4, 5)
    finally:
        tab.close()
        tab.deleteLater()
        service.close()
        qapp.setStyleSheet(original_style)
        qapp.setPalette(original_palette)
        qapp.processEvents()


def test_project_panel_defaults_to_mine_and_auto_selects_bound_project(qapp, patch_workers):
    ctx = _Context(bound_project_id=2)
    panel = ProjectListPanel(ctx)
    chosen = []
    panel.project_chosen.connect(chosen.append)
    try:
        assert panel._tab_bar.currentIndex() == 1
        panel._on_projects_loaded(
            [
                {"id": 1, "name": "Alpha"},
                {"id": 2, "name": "Beta Sync"},
            ],
            is_mine=True,
        )
        assert ctx.current_project["id"] == 2
        assert [p["id"] for p in chosen] == [2]

        # When user already selected project 1, refreshing list must not override it.
        panel._list.setCurrentRow(0)
        assert ctx.current_project["id"] == 1
        panel._on_projects_loaded([{"id": 1, "name": "Alpha"}, {"id": 2, "name": "Beta Sync"}], is_mine=True)
        assert ctx.current_project["id"] == 1
    finally:
        panel.close()
        panel.deleteLater()
        qapp.processEvents()


def test_string_detail_dialog_unified_controls_stage_badge_and_nav_delegate(qapp, patch_workers, monkeypatch):
    monkeypatch.setattr(string_detail_dialog, "ApiWorker", _Worker)
    original_style, original_palette = qapp.styleSheet(), QPalette(qapp.palette())
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(qapp, create_builtin_registry(), preferences)
    started = service.start()
    assert started.snapshot is not None
    ctx = _Context()
    rows = [
        {"id": 1, "key": "book.title", "original": "Hello\nWorld", "translation": "", "stage": STAGE_REVIEWED},
        {"id": 2, "key": "book.body", "original": "Secret", "translation": "秘密", "stage": STAGE_HIDDEN},
    ]
    dlg = string_detail_dialog.StringDetailDialog(
        rows,
        0,
        ctx,
        7,
        domain_brushes=DomainBrushes(started.snapshot),
    )
    try:
        dlg.resize(900, 560)
        dlg.show()
        qapp.processEvents()

        assert dlg._save_btn.property("tbComponentKind") == "button"
        assert dlg._save_btn.property("tbSemanticState") == "primary"
        assert dlg._det_orig.property("tbComponentKind") == "input"
        assert dlg._trans_edit.property("tbComponentKind") == "input"
        assert dlg._stage_edit.property("tbComponentKind") == "input"
        assert dlg._nav_list.property("tbParaTranzNavList") is True
        assert dlg._nav_list.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff

        assert dlg._stage_badge.isVisible()
        assert dlg._stage_badge.text() == "已审核"
        assert dlg._stage_badge.property("tbSemanticState") == "success"
        assert dlg._char_count_label.text() == "11 → 0 字"

        dlg._use_orig_btn.click()
        assert dlg._trans_edit.toPlainText() == "Hello\nWorld"
        assert dlg._char_count_label.text() == "11 → 11 字"

        dlg._stage_edit.setCurrentIndex(dlg._stage_edit.findData(STAGE_LOCKED))
        assert dlg._stage_badge.text() == "已锁定"
        assert dlg._stage_badge.property("tbSemanticState") == "error"

        light_palette = stage_palette_for_scheme(False)
        item_rect = dlg._nav_list.visualItemRect(dlg._nav_list.item(0))
        img = dlg._nav_list.viewport().grab().toImage()
        scale = img.devicePixelRatio()
        assert img.pixelColor(round((item_rect.left() + 1) * scale), round(item_rect.center().y() * scale)) == (
            light_palette.stages[STAGE_REVIEWED].accent_bar
        )
    finally:
        dlg._editor._restore_saved_values()
        dlg.close()
        dlg.deleteLater()
        service.close()
        qapp.setStyleSheet(original_style)
        qapp.setPalette(original_palette)
        qapp.processEvents()
