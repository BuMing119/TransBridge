from types import SimpleNamespace

from PyQt6.QtCore import QItemSelectionModel, QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication, QPushButton
import pytest

from transbridge.ui.context import AppContext
from transbridge.ui.paratranz import string_stage_actions, strings_tab


class Worker(QObject):
    result = pyqtSignal(object)
    error = pyqtSignal(str)
    exception = pyqtSignal(object)
    finished = pyqtSignal()

    def __init__(self, request, **_kwargs):
        super().__init__()
        self.request = request

    def start(self):
        pass


@pytest.fixture
def page(monkeypatch):
    app = QApplication.instance() or QApplication([])
    config = SimpleNamespace(token="fake", user_id=7)
    monkeypatch.setattr("transbridge.ui.context.ParatranzConfig.create_or_load", lambda: config)
    monkeypatch.setattr(strings_tab, "ApiWorker", Worker)
    monkeypatch.setattr(string_stage_actions, "ApiWorker", Worker)
    ctx = AppContext()
    ctx.current_user = {"id": 7}
    tab = strings_tab.StringsTab(ctx)
    ctx.current_project = {"id": 88, "uid": 99}
    yield ctx, tab
    tab.deleteLater()
    ctx.deleteLater()
    app.processEvents()


def select_rows(tab, stages):
    tab._on_strings_loaded([{"id": index, "stage": stage} for index, stage in enumerate(stages, 1)])
    table = tab._table
    flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
    for index in range(len(stages)):
        table.selectionModel().select(table.model().index(index, 0), flags)


@pytest.mark.parametrize(
    ("permission", "stages", "expected"),
    [
        (0, [1], ()),
        (1, [5, 9, -1], ()),
        (1, [0, 1, 5, 9, -1], (0, 1, 2, 3)),
        (2, [9, -1], ()),
        (2, [5], (0, 1, 2, 3)),
        (2, [5, 3], (0, 1, 2, 3, 5)),
        (3, [5, 9, -1], (0, 1, 2, 3, 5, 9, -1)),
        (10, [9], (0, 1, 2, 3, 5, -1)),
    ],
)
def test_current_roles_and_selected_stages_determine_available_targets(page, monkeypatch, permission, stages, expected):
    ctx, tab = page
    if permission == 10:
        ctx.current_project = {"id": 88, "uid": 7}
    elif permission:
        ctx.update_paratranz_members(88, [{"uid": 7, "permission": permission}])
    select_rows(tab, stages)
    shown = []

    def cancel(dialog):
        shown.append(tuple(dialog._stage_combo.itemData(i) for i in range(dialog._stage_combo.count())))
        assert any(button.text() == "更新" for button in dialog.findChildren(QPushButton))
        return 0

    monkeypatch.setattr(string_stage_actions._BatchStageDialog, "exec", cancel)
    assert tab._batch_stage_btn.isEnabled() == bool(expected)
    tab._batch_stage_btn.click()
    assert shown == ([expected] if expected else [])


@pytest.mark.parametrize(
    ("reply", "confirmed", "unconfirmed"),
    [([1, 2], 2, 0), ([1, 1, 999, True], 1, 1), (None, 0, 2), ("网络连接中断", 0, 2)],
)
def test_update_submits_only_editable_changed_rows_and_reports_once(page, monkeypatch, reply, confirmed, unconfirmed):
    ctx, tab = page
    ctx.update_paratranz_members(88, [{"uid": 7, "permission": 1}])
    select_rows(tab, [0, 2, 1, 5, 9, -1])
    requests, notices = [], []

    def choose(dialog):
        dialog._stage_combo.setCurrentIndex(dialog._stage_combo.findData(1))
        tab._batch_set_stage()
        return 1

    def request(project_id, op, ids, *, stage):
        requests.append((project_id, op, ids, stage))
        return reply

    monkeypatch.setattr(string_stage_actions._BatchStageDialog, "exec", choose)
    monkeypatch.setattr(
        string_stage_actions,
        "ParatranzStringsAPI",
        lambda **_: SimpleNamespace(batch_strings=request, close=lambda: None),
    )
    for method in ("information", "warning"):
        monkeypatch.setattr(
            string_stage_actions.QMessageBox, method, lambda _tab, _title, message: notices.append(message)
        )
    tab._batch_set_stage()
    worker = tab._workers[-1]
    tab._batch_set_stage()
    assert tab._workers[-1] is worker and not tab._batch_stage_btn.isEnabled()
    response = worker.request()
    if isinstance(response, str):
        worker.error.emit(response)
    else:
        worker.result.emit(response)
    worker.error.emit("迟到结果")
    worker.finished.emit()
    assert requests == [(88, "update", [1, 2], 1)]
    assert len(notices) == 1
    expected = ([f"已更新 {confirmed} 条"] if confirmed else []) + ["跳过 4 条"]
    if unconfirmed:
        expected.append(f"未确认 {unconfirmed} 条")
    assert notices[0].splitlines()[0] == "，".join(expected) + "。"
    if isinstance(response, str):
        assert response in notices[0]
    assert worker not in tab._workers


def test_revoked_permission_skips_all_before_write(page, monkeypatch):
    ctx, tab = page
    ctx.update_paratranz_members(88, [{"uid": 7, "permission": 3}])
    select_rows(tab, [0, 5])
    notices = []

    def revoke(dialog):
        dialog._stage_combo.setCurrentIndex(dialog._stage_combo.findData(9))
        ctx.update_paratranz_members(88, [{"uid": 7, "permission": 1}])
        return 1

    monkeypatch.setattr(string_stage_actions._BatchStageDialog, "exec", revoke)
    monkeypatch.setattr(
        string_stage_actions.QMessageBox, "information", lambda _tab, _title, text: notices.append(text)
    )
    before = len(tab._workers)
    tab._batch_set_stage()
    assert len(tab._workers) == before
    assert notices == ["跳过 2 条。"]


@pytest.mark.parametrize("switch_at", ("dialog", "result", "never"))
def test_account_switch_and_return_cannot_submit_or_display_stale_results(page, monkeypatch, switch_at):
    ctx, tab = page
    ctx.update_paratranz_members(88, [{"uid": 7, "permission": 1}])
    select_rows(tab, [1])
    notices = []

    def change_account():
        ctx.current_user = {"id": 8}
        ctx.current_user = {"id": 7}

    def choose(_dialog):
        if switch_at == "dialog":
            change_account()
        return 1

    monkeypatch.setattr(string_stage_actions._BatchStageDialog, "exec", choose)
    monkeypatch.setattr(
        string_stage_actions.QMessageBox, "information", lambda _tab, _title, text: notices.append(text)
    )
    before = len(tab._workers)
    tab._batch_set_stage()
    if switch_at == "dialog":
        assert len(tab._workers) == before and not notices
        return
    worker = tab._workers[-1]
    if switch_at == "result":
        change_account()
    worker.result.emit([1])
    assert notices == ([] if switch_at == "result" else ["已更新 1 条。"])
