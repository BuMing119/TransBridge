"""Management requests must not follow the user into a different project."""

from types import SimpleNamespace
from unittest.mock import Mock

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QComboBox, QFileDialog, QLineEdit, QMessageBox, QPushButton
import pytest

from tests.conftest import MockAppContext
from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from transbridge.config.paratranz import ParatranzConfig
from transbridge.config.paratranz_credentials import UnavailableCredentialStore
from transbridge.paratranz.service import ParaTranzService
from transbridge.smart_assistant.tools.tool_paratranz import _tool_get_project_info
from transbridge.ui.paratranz import files_tab, members_tab, overview_tab, terms_tab


class _Context(QObject):
    project_selected = pyqtSignal(object)
    paratranz_permissions_changed = pyqtSignal()
    project_list_changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.config = ParatranzConfig(token="synthetic", credential_store=UnavailableCredentialStore(), environment={})
        self._project = None

    @property
    def current_project(self):
        return self._project

    @current_project.setter
    def current_project(self, value):
        self._project = value
        self.project_selected.emit(value)

    def is_admin(self):
        return True

    def update_paratranz_members(self, _pid, _members):
        pass


class _Worker(QObject):
    result = pyqtSignal(object)
    error = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(self, call, *, route_http_errors=True):
        super().__init__()
        self.call = call
        self.route_http_errors = route_http_errors

    def start(self):
        pass


_DATA = {
    "files": [{"id": 11, "name": "synthetic.json", "total": 3}],
    "members": [{"id": 11, "permission": 1, "user": {"id": 10, "nickname": "Synthetic member"}}],
    "terms": {"data": [{"id": 11, "term": "Dragon", "translation": "Synthetic translation"}], "rowCount": 1},
    "overview": [{"total": 3, "translated": 1}],
}
_PAGES = {
    "files": (files_tab, files_tab.FilesTab),
    "members": (members_tab, members_tab.MembersTab),
    "terms": (terms_tab, terms_tab.TermsTab),
    "overview": (overview_tab, overview_tab.OverviewTab),
}


@pytest.fixture
def management(layout_app, monkeypatch):
    notices = []
    for method in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, method, lambda *args: notices.append(args))
    made = []

    def make(kind):
        module, cls = _PAGES[kind]
        monkeypatch.setattr(module, "ApiWorker", _Worker)
        context = _Context()
        page = cls(context)
        context.current_project = {"id": 7, "name": "Original project", "privacy": 0, "members": 1}
        page._workers[-1].result.emit(_DATA[kind])
        if hasattr(page, "_table"):
            page._table.selectRow(0)
        page.resize(760, 560)
        page.show()
        settle_layout(layout_app)
        made.append(page)
        return context, page, notices

    yield make
    for page in made:
        page.close()
        page.deleteLater()
    settle_layout(layout_app)


@pytest.mark.parametrize("count", [0, 6])
def test_overview_and_assistant_share_remote_project_details(management, monkeypatch, count):
    context, page, _ = management("overview")
    project = {"id": 12, "name": "Cloud", "privacy": 1, "members": count, "total": 750}
    api = Mock()
    api.get_project.return_value = project
    monkeypatch.setattr(ParaTranzService, "from_config", lambda config: ParaTranzService(api, Mock(), Mock(), Mock()))
    context.current_project = {"id": 12, "name": "Cached name"}
    fetch = page._workers[-2]
    fetch.result.emit(fetch.call())
    result = _tool_get_project_info({"project_id": 12}, MockAppContext())
    assert result.success
    assert result.data == {"id": 12, "name": "Cloud", "visibility": "internal", "member_count": count}
    assert page._lbl_name.toolTip() == result.data["name"]
    assert page._lbl_privacy.text() == "内部"
    assert page._lbl_members.text() == str(count)
    assert [call.args for call in api.get_project.call_args_list] == [(12,), (12,)]
    old_result = fetch.call()
    before = len(page._workers)
    context.current_project = {"id": 13, "name": "Cached", "privacy": 2, "members": 4}
    assert len(page._workers) == before + 1  # only the existing progress query
    fetch.result.emit(old_result)
    fetch.error.emit("delayed failure")
    assert (page._lbl_privacy.text(), page._lbl_members.text(), page._lbl_members.toolTip()) == ("私密", "4", "")


def test_unknown_remote_member_count_and_mismatched_project_id(management, monkeypatch):
    context, page, _ = management("overview")
    api = Mock()
    api.get_project.return_value = {"id": 12, "name": "Cloud", "privacy": 0, "total": 750}
    monkeypatch.setattr(ParaTranzService, "from_config", lambda config: ParaTranzService(api, Mock(), Mock(), Mock()))
    context.current_project = {"id": 12, "name": "Cloud"}
    fetch = page._workers[-2]
    fetch.result.emit(fetch.call())
    assert page._lbl_members.text() == "—"
    assert _tool_get_project_info({"project_id": 12}, MockAppContext()).data["member_count"] is None
    assert not _tool_get_project_info({"project_id": 13}, MockAppContext()).success


def _accept_modal(context=None):
    dialog = QApplication.activeModalWidget()
    if context is not None:
        context.current_project = {"id": 8, "name": "New project", "privacy": 1, "members": 2}
    if isinstance(dialog, QMessageBox):
        dialog.button(QMessageBox.StandardButton.Yes).click()
    else:
        for editor in dialog.findChildren(QLineEdit):
            if not editor.text():
                editor.setText("42")
        button = next(button for button in dialog.findChildren(QPushButton) if button.text() != "取消")
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)


_MODAL_ACTIONS = (
    ("files", "_delete_file"),
    ("members", "_add_member"),
    ("members", "_remove_member"),
    ("terms", "_add_term"),
    ("terms", "_edit_term"),
    ("terms", "_delete_term"),
    ("overview", "_edit_project"),
    ("overview", "_delete_project"),
)


@pytest.mark.parametrize("kind,action", _MODAL_ACTIONS)
def test_modal_action_is_cancelled_if_the_project_changes(management, kind, action):
    context, page, _notices = management(kind)
    before = len(page._workers)
    QTimer.singleShot(0, lambda: _accept_modal(context))
    getattr(page, action)()
    assert len(page._workers) == before + 1, "only the new project's read may be queued"
    assert context.current_project["id"] == 8


@pytest.mark.parametrize("action", ("_upload_new", "_reupload", "_import_translation", "_download_translation"))
def test_file_chooser_cannot_retarget_the_selected_file_to_another_project(management, monkeypatch, action):
    context, page, _notices = management("files")

    def choose(*_args):
        context.current_project = {"id": 8, "name": "New project"}
        return "synthetic.json", ""

    monkeypatch.setattr(QFileDialog, "getOpenFileName", choose)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose)
    before = len(page._workers)
    getattr(page, action)()
    assert len(page._workers) == before + 1


@pytest.mark.parametrize("kind,action", _MODAL_ACTIONS)
def test_late_management_completion_preserves_the_current_project(management, kind, action):
    context, page, notices = management(kind)
    QTimer.singleShot(0, _accept_modal)
    getattr(page, action)()
    operation = page._workers[-1]
    context.current_project = {"id": 8, "name": "New project"}
    before = len(page._workers)
    operation.result.emit({"id": 7, "name": "Old response"})
    operation.error.emit("late failure")
    assert context.current_project["id"] == 8
    assert len(page._workers) == before
    assert not notices


@pytest.mark.parametrize("kind", ("files", "members", "terms", "overview"))
def test_cleared_project_ignores_old_reads_and_errors(management, kind):
    context, page, notices = management(kind)
    old = page._workers[0]
    context.current_project = None
    old.result.emit(_DATA[kind])
    old.error.emit("old project failure")
    assert not notices
    if kind == "overview":
        assert page._prog_bar.format() == "请先选择项目"
        assert page._stat_labels["total"].text() == "—"
    else:
        assert page._table.rowCount() == 0


def test_file_project_switch_releases_the_new_pages_action_gate(management, monkeypatch):
    context, page, notices = management("files")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args: ("synthetic.json", ""))
    page._upload_new()
    old_operation = page._workers[-1]
    assert page._operation_busy
    context.current_project = {"id": 8, "name": "New project"}
    assert not page._operation_busy
    assert page._upload_btn.isEnabled()
    page._upload_new()
    current_operation = page._workers[-1]
    old_operation.error.emit("old upload failed")
    assert page._operation_busy
    assert not notices
    current_operation.error.emit("current upload failed")
    assert not page._operation_busy
    assert "current upload failed" in notices[-1][-1]


def test_invalid_member_id_keeps_the_permission_draft_open(management, monkeypatch):
    _context, page, _notices = management("members")
    observed = []

    def warn(*_args):
        dialog = QApplication.activeModalWidget()
        observed.append(dialog is not None and dialog.isVisible())
        if dialog is not None:
            QTimer.singleShot(0, dialog.reject)

    monkeypatch.setattr(QMessageBox, "warning", warn)

    def enter_invalid():
        dialog = QApplication.activeModalWidget()
        editor = dialog.findChild(QLineEdit)
        editor.setText("not-a-user-id")
        editor.setFocus()
        QTest.keyClick(editor, Qt.Key.Key_Return)

    QTimer.singleShot(0, enter_invalid)
    page._add_member()
    assert observed == [True]


def test_member_id_can_be_corrected_with_enter_without_reentering_permissions(management, monkeypatch):
    _context, page, _notices = management("members")
    observed, calls, selections = [], [], []

    def warn(*_args):
        dialog = QApplication.activeModalWidget()
        editor = dialog.findChild(QLineEdit)
        combo = dialog.findChild(QComboBox)
        observed.append((editor.text(), combo.currentData()))

        def correct():
            selections.append(editor.hasSelectedText())
            editor.selectAll()
            QTest.keyClicks(editor, "42")
            QTest.keyClick(editor, Qt.Key.Key_Return)

        QTimer.singleShot(0, correct)

    monkeypatch.setattr(QMessageBox, "warning", warn)
    monkeypatch.setattr(
        members_tab,
        "ParatranzMembersAPI",
        lambda **_kwargs: SimpleNamespace(add_member=lambda *args: calls.append(args)),
    )

    def enter_invalid():
        dialog = QApplication.activeModalWidget()
        editor = dialog.findChild(QLineEdit)
        dialog.findChild(QComboBox).setCurrentIndex(1)
        editor.setText("invalid")
        editor.setFocus()
        QTest.keyClick(editor, Qt.Key.Key_Return)

    QTimer.singleShot(0, enter_invalid)
    page._add_member()
    page._workers[-1].call()
    assert observed == [("invalid", 2)]
    assert selections == [True]
    assert calls == [(7, 42, 2)]


@pytest.mark.parametrize("kind,action", _MODAL_ACTIONS)
def test_confirmed_management_action_keeps_its_original_api_target(management, monkeypatch, kind, action):
    _context, page, _notices = management(kind)
    calls = []

    class API:
        def __init__(self, **_kwargs):
            pass

        def __getattr__(self, method):
            return lambda *args: calls.append((method, args))

    api_names = {
        "files": "ParatranzFilesAPI",
        "members": "ParatranzMembersAPI",
        "terms": "ParatranzTermsAPI",
        "overview": "ParatranzProjectAPI",
    }
    monkeypatch.setattr(_PAGES[kind][0], api_names[kind], API)
    QTimer.singleShot(0, _accept_modal)
    getattr(page, action)()
    operation = page._workers[-1]
    operation.call()
    assert len(calls) == 1
    assert calls[0][1][0] == 7
    if action in ("_delete_file", "_remove_member", "_edit_term", "_delete_term"):
        assert calls[0][1][1] == 11


@pytest.mark.parametrize("kind", ("files", "members", "terms"))
def test_current_read_failure_explains_refresh_and_can_retry(management, kind):
    _context, page, notices = management(kind)
    old = page._workers[-1]
    old.error.emit("synthetic read failure")
    assert "synthetic read failure" in notices[-1][-1]
    assert "刷新" in notices[-1][-1]
    QTest.mouseClick(page._refresh_btn, Qt.MouseButton.LeftButton)
    retry = page._workers[-1]
    assert retry is not old
    notices.clear()
    old.error.emit("late failure")
    retry.result.emit(_DATA[kind])
    assert page._table.rowCount() == 1
    assert not notices


@pytest.mark.parametrize("kind,action", _MODAL_ACTIONS)
def test_returning_to_original_project_does_not_revive_an_old_operation(management, kind, action):
    context, page, notices = management(kind)
    QTimer.singleShot(0, _accept_modal)
    getattr(page, action)()
    operation = page._workers[-1]
    context.current_project = {"id": 8, "name": "Other project"}
    context.current_project = {"id": 7, "name": "Current project"}
    before = len(page._workers)
    operation.result.emit({"id": 7, "name": "Stale edit"})
    operation.error.emit("stale failure")
    assert context.current_project["name"] == "Current project"
    assert len(page._workers) == before
    assert not notices


@pytest.mark.parametrize("change", ["project", "return_project", "term", "return_term", "clear", "reload"])
def test_term_history_ignores_stale_success_and_error(management, monkeypatch, change):
    context, page, notices = management("terms")
    popup = Mock()
    monkeypatch.setattr(terms_tab, "TermHistoryDialog", popup)
    first = _DATA["terms"]["data"][0]
    second = {"id": 22, "term": "Second"}
    page._on_loaded([first, second], 2)
    page._table.selectRow(0)
    page._history_btn.click()
    old = page._workers[-1]
    if change in {"project", "return_project"}:
        context.current_project = {"id": 8}
        if change == "return_project":
            context.current_project = {"id": 7}
            page._workers[-1].result.emit(_DATA["terms"])
            page._table.selectRow(0)
    elif change == "clear":
        page._table.clearSelection()
    elif change == "reload":
        page._on_loaded([second], 1)
    else:
        page._table.selectRow(1)
        if change == "return_term":
            page._table.selectRow(0)

    has_selection = page._selected_term() is not None
    assert page._history_btn.isEnabled() == has_selection
    assert page._history_btn.text() == "查看历史"
    if has_selection:
        page._history_btn.click()
    old.result.emit([{"id": 1}])
    old.error.emit("stale history failure")
    assert not popup.called and not notices
    assert not page._history_btn.isEnabled()
    assert page._history_btn.text() == ("加载中…" if has_selection else "查看历史")


def test_current_term_history_retries_after_error_and_displays_once(management, monkeypatch):
    context, page, notices = management("terms")
    popup = Mock()
    monkeypatch.setattr(terms_tab, "TermHistoryDialog", popup)
    page._history_btn.click()
    failure = page._workers[-1]
    assert not page._history_btn.isEnabled()
    assert not failure.route_http_errors
    page._view_history()
    assert page._workers[-1] is failure
    failure.error.emit("current history failure")
    assert page._history_btn.isEnabled() and page._history_btn.text() == "查看历史"
    assert notices[-1][-1] == "current history failure"

    page._history_btn.click()
    current = page._workers[-1]
    history = [{"operation": "create"}]
    api_factory = Mock()
    api = api_factory.return_value
    api.get_term_history.return_value = {"results": history}
    monkeypatch.setattr(terms_tab, "ParatranzHistoryAPI", api_factory)
    initial_url = context.config.base_url
    context.config.base_url = "https://synthetic.invalid/api"
    failure.result.emit([])
    current.result.emit(current.call())
    api.get_term_history.assert_called_once_with(7, 11)
    api.close.assert_called_once_with()
    assert api_factory.call_args.kwargs["config"].base_url == initial_url
    current.finished.emit()
    assert current not in page._workers
    popup.assert_called_once_with("Dragon", history, parent=page)
    popup.return_value.exec.assert_called_once_with()
    assert page._history_btn.isEnabled() and page._history_btn.text() == "查看历史"
