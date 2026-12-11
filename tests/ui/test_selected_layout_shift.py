"""Geometry invariants for the selected Workbench and desktop layout fixes."""

from dataclasses import replace
from types import SimpleNamespace

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QDialog, QPlainTextEdit
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from tests.ui.test_paratranz_layout_stability import _Context
from tests.ui.test_ui_settings_dialog import _dialog
from tests.ui.tools.terminology.test_manual_pagination import _Pool
from transbridge.application.terminology import Page
from transbridge.config.llm import LLMConfig
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.converter.translation_entry import STAGE_TRANSLATED, TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.ui import context as context_module
from transbridge.ui.dialogue.view import DialogueEditorView
from transbridge.ui.foundation.components import SemanticState
from transbridge.ui.paratranz.files_tab import FilesTab
from transbridge.ui.paratranz.string_detail_dialog import StringDetailDialog
from transbridge.ui.paratranz.strings_tab import StringsTab
from transbridge.ui.settings.sections import SettingsSection
from transbridge.ui.shell.file_desk_view import FileDeskState, FileDeskView
from transbridge.ui.shell.start_center import RecentProjectViewState
from transbridge.ui.shell.start_center_landing import StartCenterLanding
from transbridge.ui.shell.task_center import TaskCenterPanel
from transbridge.ui.tools.terminology.draft_view import DraftView
from transbridge.ui.tools.terminology.effective_view import EffectiveTermsView
from transbridge.ui.tools.terminology.paged_models import KeysetPagedTableModel, PagedColumn
from transbridge.ui.workbench._parse_config_dialog import ParseConfigDialog
from transbridge.ui.workbench.terminology_profile_bar import TerminologyProfileBarState
from transbridge.ui.workbench.translation_import_dialog import TranslationImportDialog
from transbridge.ui.workbench.widget import WorkbenchWidget

LONG_ERROR = "Diagnostic details for the original failure.\n" * 24
ENTRY = TranslationEntry("id", "key", "Original", "", 0, "INFO:NAM1")


@pytest.fixture(params=[(1050, 9), (610, 14)], ids=["standard", "narrow-14pt"])
def show(request, layout_app, own_window):
    width, font_size = request.param

    def display(widget):
        own_window(widget)
        widget.setStyleSheet(
            widget.styleSheet() + f"\nQPushButton, QToolButton, QLabel {{ font-size: {font_size}pt; }}"
        )
        widget.resize(width, 660)
        widget.show()
        settle_layout(layout_app)
        return widget

    return display


def _geometry(app, root, *targets):
    settle_layout(app)
    return (root.size(), *((widget.mapTo(root, QPoint()), widget.size()) for widget in targets))


def _context(monkeypatch):
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: SimpleNamespace(token=""))
    return context_module.AppContext()


def test_workbench_feedback_and_progress_keep_table_rect(layout_app, show, monkeypatch):
    context = _context(monkeypatch)
    widget = WorkbenchWidget(context)
    slot = context_module.CollectionSlot(label="Demo", collection=TranslationEntryCollection([ENTRY]))
    context.add_slot("demo", slot)
    show(widget)
    table = widget.preview._table

    def snapshot():
        return _geometry(layout_app, widget, table.horizontalHeader(), table.viewport())

    before = snapshot()
    footer = widget.preview._footer
    for terminology, error in (("Preview in use", ""), ("Preview in use", LONG_ERROR), ("", ""), ("", "Read failed")):
        footer.set_terminology(terminology)
        footer.set_error(error)
        assert snapshot() == before
    footer.set_terminology("Preview in use")
    footer.set_error(LONG_ERROR)
    assert footer._feedback.label.message.startswith(LONG_ERROR.rstrip())
    assert "Preview in use" in footer._feedback.label.message
    assert footer._feedback.details.focusPolicy() is Qt.FocusPolicy.StrongFocus
    for total, text in ((None, "待统计"), (0, "0.0%"), (10, "40.0%"), (0, "0.0%")):
        widget._update_translation_progress(SimpleNamespace(total=total, completed=4))
        assert widget._translation_progress_label.full_text == text
        assert snapshot() == before


def test_collapsed_project_configuration_keeps_badge_and_content_rect(layout_app, show, monkeypatch):
    ctx = _context(monkeypatch)
    root = WorkbenchWidget(ctx, terminology_profile_factory=SimpleNamespace())
    ctx.add_slot("demo", context_module.CollectionSlot(label="Demo", collection=TranslationEntryCollection([ENTRY])))
    show(root)
    config = root._project_configuration
    table = root.preview._table
    targets = (config.badge, table.horizontalHeader(), table.viewport())
    before = _geometry(layout_app, root, *targets)
    assert config.badge.text() == "译名"
    revision = SimpleNamespace(name="Preview", profile_id="p", revision=1)
    for state, caption in (
        (TerminologyProfileBarState(loading=True), "读取中"),
        (TerminologyProfileBarState(selected_revision=revision), "预览"),
        (TerminologyProfileBarState(load_error=LONG_ERROR, detail=LONG_ERROR), "错误"),
        (TerminologyProfileBarState(enabled=True), "已应用"),
    ):
        root._terminology_profile_bar.render(state)
        assert config.isHidden() and config.badge.text() == caption
        assert _geometry(layout_app, root, *targets) == before


def test_draft_filters_wrap_and_return_to_one_row(layout_app, show):
    model = KeysetPagedTableModel(
        lambda _ref, _request: Page((), "snapshot", total=0),
        (PagedColumn("term", "术语", str),),
        manual_paging=True,
        thread_pool=_Pool(),
    )
    widget = show(DraftView(model))
    bar = widget.filters
    controls = (bar.search, bar.scope, bar.status, bar.apply_button, bar.reset_button, widget.add_button)
    for width in (1050, 425, 1050):
        widget.resize(width, widget.height())
        settle_layout(layout_app)
        assert all(control.isVisible() and bar.rect().contains(control.geometry()) for control in controls)
        assert all(
            not control.geometry().intersects(other.geometry())
            for index, control in enumerate(controls)
            for other in controls[index + 1 :]
        )
        assert (widget.add_button.y() > bar.search.y()) == (width == 425)


@pytest.mark.parametrize("view_type", [DraftView, EffectiveTermsView])
def test_terminology_selection_keeps_table_rect(layout_app, show, view_type):
    pool = _Pool()
    model = KeysetPagedTableModel(
        lambda _ref, _request: Page(("first", "second"), "snapshot", total=2),
        (PagedColumn("term", "术语", str),),
        manual_paging=True,
        thread_pool=pool,
    )
    model.set_query("terms")
    pool.drain()
    widget = show(view_type(model))
    narrow_draft = view_type is DraftView and widget.width() < 700
    if narrow_draft:
        widget.resize(425, widget.height())
    table = widget.table
    before = _geometry(layout_app, widget, table.horizontalHeader(), table.viewport())
    table.selectRow(0)
    assert _geometry(layout_app, widget, table.horizontalHeader(), table.viewport()) == before
    if view_type is DraftView:
        table.selectAll()
        assert not widget.edit_button.isEnabled() and widget.suppress_button.isEnabled()
        assert _geometry(layout_app, widget, table.horizontalHeader(), table.viewport()) == before
        if narrow_draft:
            overflow = widget.row_actions.more_button
            assert overflow.isVisible()
            widget.row_actions._populate_menu()
            enable = next(action for action in overflow.menu().actions() if action.text() == "启用")
            batches = []
            widget.batch_requested.connect(lambda items, operation: batches.append((items, operation)))
            enable.trigger()
            assert batches == [(("first", "second"), "reenable")]
    table.clearSelection()
    assert _geometry(layout_app, widget, table.horizontalHeader(), table.viewport()) == before
    model.close()


def test_file_transfer_keeps_table_height_and_detail_split(layout_app, show):
    tab = show(FilesTab(_Context()))
    targets = (tab._table.horizontalHeader(), tab._table.viewport(), tab._detail_box)
    before = _geometry(layout_app, tab, *targets)
    for message in ("Uploading", LONG_ERROR):
        tab._show_progress(message)
        assert _geometry(layout_app, tab, *targets) == before
    tab._hide_progress()
    assert _geometry(layout_app, tab, *targets) == before


def test_query_feedback_keeps_create_table_and_action_slot(layout_app, show):
    context = _Context()
    tab = show(StringsTab(context))
    feedback = tab._feedback
    feedback.cooldown(context.config)
    targets = (tab._create_btn, tab._query_btn, tab._table.horizontalHeader(), tab._table.viewport())
    before = _geometry(layout_app, tab, *targets)
    feedback._show_wait(tab._strings_gen, 60)
    assert feedback.cancel.isVisible()
    feedback.cancel.setFocus()
    cancel_position = feedback.cancel.mapTo(tab, QPoint())
    feedback._show_wait(tab._strings_gen, 22)
    assert feedback.cancel.hasFocus()
    assert _geometry(layout_app, tab, *targets) == before
    feedback._show_action(feedback.login)
    feedback.status.setText(LONG_ERROR)
    assert feedback.login.hasFocus() and feedback.login.mapTo(tab, QPoint()) == cancel_position
    assert _geometry(layout_app, tab, *targets) == before
    feedback.clear()
    assert feedback._details.hasFocus()
    assert _geometry(layout_app, tab, *targets) == before


def test_string_detail_switch_keeps_source_and_translation_rect(layout_app, show):
    context = SimpleNamespace(config=SimpleNamespace(token=""), current_user={"id": 1})
    rows = [
        {"id": 1, "key": "short", "context": "short", "original": "A", "translation": "甲", "stage": 0},
        {"id": 2, "key": LONG_ERROR, "context": LONG_ERROR, "original": "B", "translation": "乙", "stage": 9},
    ]
    dialog = show(StringDetailDialog(rows, 0, context, 1))
    targets = (dialog._det_orig, dialog._trans_edit, dialog._copy_key_btn)
    before = _geometry(layout_app, dialog, *targets)
    dialog._go_next()
    assert dialog._det_key.message == LONG_ERROR and dialog._det_ctx.message == LONG_ERROR
    assert _geometry(layout_app, dialog, *targets) == before
    dialog._go_prev()
    assert _geometry(layout_app, dialog, *targets) == before


def test_file_desk_progress_error_keeps_workbench_action_rect(layout_app, show):
    view = FileDeskView()
    state = FileDeskState(source_name="demo.xml", source_path="C:/demo.xml")
    view.set_state(state)
    show(view)
    targets = (view._buttons["open_workbench"], view._details)
    before = _geometry(layout_app, view, *targets)
    assert "统计" in view._progress_numbers.full_text
    for update in (replace(state, total_count=0, translated_count=0), replace(state, progress_error=LONG_ERROR), state):
        view.set_state(update)
        assert _geometry(layout_app, view, *targets) == before


def test_dialogue_confirmation_captions_keep_both_button_rects(layout_app, show):
    view = DialogueEditorView()
    view.set_record_available(True)
    view.show_entry(ENTRY, "")
    show(view)
    targets = (view.apply_next_button, view.apply_button, view.confirm_menu_button)
    before = _geometry(layout_app, view, *targets)
    for entry in (ENTRY, TranslationEntry("id", "key", "Original", "译文", STAGE_TRANSLATED, "INFO:NAM1")):
        view.show_entry(entry, entry.translation)
        for advance, position in ((True, 0), (False, 0), (True, 1)):
            view.auto_advance_checkbox.setChecked(advance)
            view.show_navigation(position, 2, True)
            assert view.apply_next_button.text() == view.apply_next_button.accessibleName()
            assert _geometry(layout_app, view, *targets) == before


def test_start_center_opening_and_failure_keep_project_list_rect(layout_app, show):
    landing = show(StartCenterLanding())
    projects = landing._projects_panel
    projects.render((RecentProjectViewState("demo", "Demo", "C:/demo.json", True),), current=False)
    assert projects.project_list.isVisible() and projects.project_list.count() == 1
    targets = (projects.project_list.viewport(), projects.open_status, projects.browse_button)
    before = _geometry(layout_app, landing, *targets)
    landing.set_project_opening("Opening project")
    assert _geometry(layout_app, landing, *targets) == before
    landing.set_project_opening(None)
    projects.set_recovery_status("恢复工程", SemanticState.INFO, "restoring-last")
    assert projects.open_status.text() == "恢复中…"
    assert _geometry(layout_app, landing, *targets) == before
    projects.set_recovery_status("", SemanticState.DEFAULT, "start-center-empty")
    projects.set_opening_failure(LONG_ERROR)
    landing.set_project_opening(None)
    assert projects.open_status.isEnabled()
    assert projects.open_status.accessibleDescription() == LONG_ERROR
    assert _geometry(layout_app, landing, *targets) == before


def test_task_center_long_error_keeps_list_viewport(layout_app, show):
    panel = show(TaskCenterPanel())
    before = _geometry(layout_app, panel, panel._current.viewport())
    for status in ("Short error", LONG_ERROR, ""):
        panel.show_error(status)
        assert _geometry(layout_app, panel, panel._current.viewport()) == before
    panel.show_error(LONG_ERROR)
    details = panel._reason.parentWidget().details
    details.setFocus()
    assert details.hasFocus()
    QTest.keyClick(details, Qt.Key.Key_Space)
    detail_dialog = panel.findChild(QDialog)
    assert detail_dialog.windowTitle() == "任务操作与恢复说明"
    assert detail_dialog.findChild(QPlainTextEdit).toPlainText() == LONG_ERROR
    detail_dialog.close()


def test_settings_feedback_keeps_form_viewport_and_scroll(layout_app, show):
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service, dialog = _dialog(layout_app, preferences, llm_config=LLMConfig())
    try:
        dialog.select_section(SettingsSection.AI_SERVICE)
        show(dialog)
        scroll = dialog._stack.currentWidget()
        bar = scroll.verticalScrollBar()
        bar.setValue(bar.maximum())
        position = bar.value()
        targets = (scroll.viewport(), dialog._apply_button)
        before = _geometry(layout_app, dialog, *targets)
        for notice in ("Saved", LONG_ERROR, ""):
            dialog._show_notice(notice, error=notice == LONG_ERROR)
            assert _geometry(layout_app, dialog, *targets) == before
            assert bar.value() == position
    finally:
        dialog.reject()
        service.close()


@pytest.mark.parametrize("parse", [True, False], ids=["parse", "import"])
def test_dialog_validation_keeps_confirm_and_window_rect(layout_app, show, parse):
    dialog = show(ParseConfigDialog() if parse else TranslationImportDialog(SimpleNamespace(label="Demo")))
    button = dialog._ok_btn if parse else dialog.import_button
    label = dialog._feedback if parse else dialog.feedback
    before = _geometry(layout_app, dialog, button)
    button.click()
    assert label.message
    assert _geometry(layout_app, dialog, button) == before
    label.setText(LONG_ERROR)
    assert _geometry(layout_app, dialog, button) == before
    (dialog._esp_input if parse else dialog.source_input).setText("C:/corrected.xml")
    assert not label.message
    assert _geometry(layout_app, dialog, button) == before
