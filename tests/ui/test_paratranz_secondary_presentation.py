"""Full-text navigation, native form behavior, and live ParaTranz theme rendering."""

from collections import Counter
from types import SimpleNamespace

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QPalette, QTextDocumentFragment
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QGroupBox,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTextEdit,
)
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from tests.ui.test_paratranz_panel_polish import _Context, patch_workers as patch_workers
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.ui.foundation import RgbaColor, contrast_ratio, create_builtin_registry
from transbridge.ui.foundation.theme_service import ThemePreference, ThemeService
from transbridge.ui.paratranz import (
    files_tab,
    history_tab,
    issues_tab,
    mails_dialog,
    overview_tab,
    terms_tab,
    user_dialog,
)
from transbridge.ui.paratranz.navigation import ParaTranzNavigation
from transbridge.ui.paratranz.project_dialogs import EditProjectDialog
from transbridge.ui.paratranz.project_panel import NewProjectDialog, ProjectListPanel
from transbridge.ui.paratranz.string_detail_dialog import StringDetailDialog
from transbridge.ui.paratranz.string_dialogs import _CreateStringDialog
from transbridge.ui.paratranz.term_dialogs import TermFormDialog, TermHistoryDialog

LONG = "<b>" + "相同前缀" * 75 + "</b>\n"


@pytest.fixture
def windows(layout_app, monkeypatch, patch_workers):  # noqa: F811 - imported fixture
    ctx = _Context()
    ctx.config.token = ""
    ctx.current_user = {}
    monkeypatch.setattr(mails_dialog.MailsDialog, "_load_mails", lambda self: None)
    made = []

    def show(widget):
        made.append(widget)
        widget.show()
        settle_layout(layout_app)
        return widget

    yield ctx, show
    for window in reversed(made):
        window.close()
        window.deleteLater()


def _copy(current_view, app):
    current_view.setFocus()
    app.clipboard().clear()
    QTest.keyClick(current_view, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    return app.clipboard().text()


def _plain(tooltip):
    return QTextDocumentFragment.fromHtml(tooltip).toPlainText() if Qt.mightBeRichText(tooltip) else tooltip


def test_full_string_term_issue_project_and_history_keyboard_navigation(windows, layout_app, monkeypatch):
    ctx, show = windows
    values = (LONG + "甲", LONG + "乙")
    terms = show(terms_tab.TermsTab(ctx))
    terms._on_loaded([{"note": v} for v in values], 2)
    hist = show(history_tab.HistoryTab(ctx))
    hist._on_history_loaded([{"from": values[0], "to": values[1]}])
    issues = show(issues_tab.IssuesTab(ctx))
    issues._on_issues_loaded([{"id": i + 1, "title": v} for i, v in enumerate(values)])
    projects = show(ProjectListPanel(ctx))
    projects._all_projects = [{"id": i + 1, "name": v} for i, v in enumerate(values)]
    projects._apply_filter()
    detail = show(StringDetailDialog([{"id": i, "original": v} for i, v in enumerate(values)], 0, ctx, 10))

    for table, row, col in ((terms._table, 1, 3), (hist._hist_table, 0, 6)):
        table.setCurrentCell(row, col)
        item = table.currentItem()
        assert item.text() == _plain(item.toolTip()) == values[1]
        assert _copy(table, layout_app) == values[1]
    for view in (issues._list, projects._list, detail._nav_list):
        view.setCurrentRow(0)
        QTest.keyClick(view, Qt.Key.Key_Down)
        assert values[1] in _plain(view.currentItem().toolTip())
        assert _copy(view, layout_app) == values[1]
        assert view.visualItemRect(view.currentItem()).width() <= view.viewport().width()

    opened = []

    def capture(dialog):
        splitter = dialog.findChild(QSplitter)
        assert splitter.property("tbParaTranzSplitter")
        opened.append([splitter.widget(i).findChild(QTextEdit).toPlainText() for i in range(2)])
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", capture)
    hist.resize(1000, 500)
    hist.activateWindow()
    hist._hist_table.setFocus()
    settle_layout(layout_app)
    QTest.keyClick(hist._hist_table, Qt.Key.Key_Return)
    assert opened == [list(values)]
    pos = hist._hist_table.visualItemRect(hist._hist_table.currentItem()).center()
    QTest.mouseClick(hist._hist_table.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    QTest.mouseDClick(hist._hist_table.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    assert opened == [list(values), list(values)]


@pytest.mark.parametrize("kind", ["string", "term", "new_project", "edit_project"])
def test_tall_forms_expand_notes_and_keep_plain_multiline_payload(windows, layout_app, kind, monkeypatch):
    _ctx, show = windows
    value = LONG + "尾部"
    if kind == "string":
        dialog = _CreateStringDialog([{"id": 8, "name": "file"}])
        target, key = dialog._translation, "translation"
        notices = []
        monkeypatch.setattr(QMessageBox, "warning", lambda *args: notices.append(args[2]))
        for expected in ("键名不能为空", "原文不能为空"):
            dialog._validate()
            assert notices[-1] == expected
            dialog._key.setText("test")
        dialog._original.setText(value)
        dialog._context.setText("context")
        dialog._file_combo.setCurrentIndex(1)
        for field in (dialog._key, dialog._original, dialog._context, dialog._file_combo, dialog._stage_combo):
            assert field.property("tbComponentKind") == "input"
        assert dialog.get_data()["file"] == 8
    elif kind == "term":
        dialog = TermFormDialog({"term": "a", "translation": "b", "note": value})
        target, key = dialog._note_input, "note"
        assert target.toPlainText() == value
    else:
        dialog = (
            EditProjectDialog({"name": "existing", "desc": value}) if kind == "edit_project" else NewProjectDialog()
        )
        target, key = dialog._desc, "desc"
    show(dialog)
    dialog.resize(510, dialog.minimumSizeHint().height() + 40)
    settle_layout(layout_app)
    small = target.size()
    dialog.resize(510, dialog.height() + 170)
    settle_layout(layout_app)
    assert target.property("tbComponentKind") == "input"
    assert target.width() > dialog.width() * 0.90
    assert target.height() > small.height() + 100
    assert not target.acceptRichText()
    target.setPlainText(value)
    QTest.keyClick(target, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(target, Qt.Key.Key_Return)
    QTest.keyClicks(target, "end")
    assert dialog.get_data()[key] == value + "\nend"
    assert dialog.isVisible()
    assert any(btn.property("tbSemanticState") == "primary" for btn in dialog.findChildren(QPushButton))


def test_active_profile_term_surfaces_and_splitters(windows):
    ctx, show = windows
    profile = show(user_dialog.UserInfoDialog(ctx))
    assert all(group.property("tbParaTranzCard") for group in profile.findChildren(QGroupBox))
    assert all(editor.property("tbComponentKind") == "input" for editor in profile._profile_inputs.values())
    assert (
        next(b for b in profile.findChildren(QPushButton) if b.text() == "保存资料").property("tbSemanticState")
        == "primary"
    )
    hist = show(TermHistoryDialog("术语", [{"from": LONG + "甲", "to": LONG + "乙"}]))
    for table in (profile._activity_table, hist._table):
        assert table.parentWidget().objectName() == "tbTableSurface"
        assert table.property("tbComponentKind") == "table"
        assert table.verticalHeader().isHidden() and not table.showGrid() and not table.alternatingRowColors()
    assert _plain(hist._table.item(0, 5).toolTip()) == LONG + "乙"
    for tab in (files_tab.FilesTab(ctx), issues_tab.IssuesTab(ctx), mails_dialog.MailsDialog(ctx)):
        assert show(tab).findChild(QSplitter).property("tbParaTranzSplitter")


def _colors(widget):
    image = widget.grab().toImage()
    return Counter(
        image.pixelColor(x, y).name() for y in range(3, image.height() - 3) for x in range(3, image.width() - 3)
    )


def test_prepend_older_mail_preserves_visible_message_and_scroll_position(windows, layout_app):
    ctx, show = windows
    view = show(mails_dialog.MailsDialog(ctx))
    view._activate_conversation(2, "联系人")

    def page(first, last):
        return [
            {"id": i, "from": 2, "createdAt": f"{i:04}", "content": f"Message {i}\n&lt; & 中文"}
            for i in range(first, last + 1)
        ]

    view._on_conversation_loaded(page(51, 100), before=None)
    settle_layout(layout_app)
    scroll = view._msg_scroll
    bar = scroll.verticalScrollBar()
    assert bar.maximum() > scroll.height()
    bar.setValue(bar.maximum() // 3)

    def visible_messages():
        result = {}
        for i in range(view._msg_layout.count() - 1):
            bubble = view._msg_layout.itemAt(i).widget().findChild(QLabel)
            top = bubble.mapTo(scroll.viewport(), QPoint()).y()
            if 0 <= top < scroll.viewport().height():
                result[bubble.text()] = top
        return result

    before = visible_messages()
    assert before
    view._on_conversation_loaded(page(1, 50), before=51)
    settle_layout(layout_app)
    assert visible_messages() == before


def test_mail_and_all_overview_chips_render_live_application_palette(windows, layout_app):
    ctx, show = windows
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(layout_app, create_builtin_registry(), preferences)
    service.start()
    try:
        mails = show(mails_dialog.MailsDialog(ctx))
        mails._my_uid = 1
        mails._on_mails_loaded([{"uid": 2, "user": {"nickname": "昵称"}, "content": LONG + "尾", "unreadCount": 1}])
        item = mails._conv_list.item(0)
        assert item.text().startswith("[未读] 昵称") and item.text().endswith("尾")
        assert LONG + "尾" in _plain(item.toolTip())
        assert mails._conv_list.visualItemRect(item).width() <= mails._conv_list.viewport().width()
        assert mails._send_input.property("tbComponentKind") == "input"
        plain = "<b>literal</b> & text"
        html = (
            '<style>p {color:red}</style><p style="color:#000000;background-color:#ffffff">'
            '<strong>MMMM</strong> &amp; text<img src="file:secret" alt="图">'
            '<a href="file:secret">本地</a><a href="https://example.test/">链接</a></p>'
        )
        mails._on_conversation_loaded([{"from": 2, "content": plain}, {"from": 1, "html": html}], before=None)
        received, sent = (
            next(w for w in mails.findChildren(QLabel) if w.accessibleName() == name)
            for name in ("收到的私信", "我发送的私信")
        )
        assert received.textFormat() == Qt.TextFormat.PlainText and received.text() == plain
        assert sent.textFormat() == Qt.TextFormat.RichText and "<strong>MMMM</strong>" in sent.text()
        assert sent.accessibleDescription() == "MMMM & text图本地链接"
        assert "file:" not in sent.text() and "color" not in sent.text()
        assert 'href="https://example.test/"' in sent.text() and not sent.openExternalLinks()
        for label, expected in ((received, plain), (sent, "MMMM & text图本地链接")):
            QTest.keyClick(label, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
            assert _copy(label, layout_app) == expected
            label.setSelection(0, 0)
        overview = show(overview_tab.OverviewTab(ctx))
        chips = [f for f in overview.findChildren(QFrame) if f.property("tbParaTranzChip")]
        assert len(chips) == 5
        nav = show(ParaTranzNavigation())
        nav.set_project({"id": 1, "name": "测试"}, is_sync_target=True)
        seen = []
        for mode in (ThemeMode.LIGHT, ThemeMode.DARK):
            service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False)
            settle_layout(layout_app)
            for chip in chips:
                colors = _colors(chip)
                palette = layout_app.palette()
                assert colors[palette.midlight().color().name()] > 20
            assert _colors(nav.sync_status_badge)[palette.light().color().name()] > 20
            colors = _colors(sent)
            bg = colors.most_common(1)[0][0]
            text = sent.palette().color(QPalette.ColorRole.WindowText).name()
            assert colors[text] >= 5
            assert contrast_ratio(RgbaColor.from_hex(text), RgbaColor.from_hex(bg)) >= 4.5
            seen.append((text, bg, palette.midlight().color().name()))
        assert all(a != b for a, b in zip(*seen, strict=True))
    finally:
        service.close()
