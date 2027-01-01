from __future__ import annotations

from functools import partial
from types import SimpleNamespace

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
import pytest

from transbridge.application.contracts import Diagnostic
from transbridge.application.ports.paratranz import ParaTranzProject
from transbridge.application.projects import ParaTranzTargetSource, ParaTranzTargetStatus, ResolvedParaTranzTarget
import transbridge.ui.workbench.remote_target_dialog as remote_target_dialog
import transbridge.ui.workbench.remote_target_view as remote_target_view


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


class _Signal:
    def __init__(self) -> None:
        self._callbacks = []

    def connect(self, callback) -> None:
        self._callbacks.append(callback)

    def emit(self, *args) -> None:
        for callback in tuple(self._callbacks):
            callback(*args)


class _ControlledWorker:
    instances = []

    def __init__(self, fn, *args, route_http_errors=True, cancel_read_on_close=None, **kwargs) -> None:
        self.run_request = partial(fn, *args, **kwargs)
        self.result = _Signal()
        self.error = _Signal()
        self.finished = _Signal()
        self.running = False
        self.deleted = False
        self.instances.append(self)

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:  # noqa: N802 - QThread compatibility
        return self.running

    def deleteLater(self) -> None:  # noqa: N802 - QObject compatibility
        self.deleted = True

    def finish(self) -> None:
        self.running = False
        self.finished.emit()


def test_reject_cancels_catalog_request_and_defers_destruction_until_worker_finishes(qapp, monkeypatch) -> None:
    _ControlledWorker.instances.clear()
    monkeypatch.setattr(remote_target_dialog, "ApiWorker", _ControlledWorker)
    context = SimpleNamespace(
        config=SimpleNamespace(token="configured", base_url="https://paratranz.cn", user_id=7),
        current_user={"id": 7},
    )
    dialog = remote_target_view.ParaTranzTargetDialog(
        context,
        remote_target_view.ParaTranzProjectCatalog(),
        0,
    )
    worker = _ControlledWorker.instances[-1]

    dialog.reject()

    assert dialog._closing is True
    assert dialog._cancellation is not None and dialog._cancellation.is_cancelled
    assert worker in dialog._workers

    worker.finish()

    assert dialog._closing is False
    assert dialog._workers == []
    assert worker.deleted is True
    dialog.deleteLater()
    qapp.processEvents()


def test_cancel_during_binding_recheck_discards_late_success(qapp, monkeypatch):
    monkeypatch.setattr(remote_target_dialog, "ApiWorker", _ControlledWorker)
    context = SimpleNamespace(
        active_project_id="local",
        config=SimpleNamespace(token="configured", base_url="https://paratranz.cn", user_id=7),
        current_user={"id": 7},
    )
    dialog = remote_target_view.ParaTranzTargetDialog(
        context,
        remote_target_view.ParaTranzProjectCatalog(),
        0,
        binding_selection=remote_target_view.BindingSelection.capture(context),
    )
    worker = _ControlledWorker.instances[-1]
    project = ParaTranzProject(99, "Candidate")
    worker.result.emit((project,))
    worker.finish()
    dialog._list.setCurrentRow(0)
    dialog._ok.click()
    validation = _ControlledWorker.instances[-1]
    assert validation is not worker and not dialog._ok.isEnabled()
    dialog.reject()
    assert dialog._closing and dialog._cancellation.is_cancelled
    validation.result.emit(project)
    validation.finish()
    assert not dialog._workers and not dialog._closing
    assert not dialog.result() and dialog.verified_project is None
    dialog.deleteLater()
    qapp.processEvents()


@pytest.fixture
def binding_view(qapp):
    operations = []
    context = SimpleNamespace(
        active_project_id="local-project",
        project_opening=False,
        project_view_failed=False,
        config=SimpleNamespace(token="configured", base_url="https://paratranz.cn", user_id=7),
        current_user={"id": 7},
        paratranz_binding_changed=_Signal(),
        config_changed=_Signal(),
        user_changed=_Signal(),
        project_changed=_Signal(),
        resolve_paratranz_target=lambda: ResolvedParaTranzTarget(
            42,
            "远端项目",
            "https://paratranz.cn",
            7,
            ParaTranzTargetSource.PROJECT_BINDING,
            ParaTranzTargetStatus.AVAILABLE,
        ),
        set_paratranz_binding=lambda binding: operations.append(binding) or SimpleNamespace(is_success=True),
        clear_paratranz_binding=lambda: operations.append("clear") or SimpleNamespace(is_success=True),
    )
    view = remote_target_view.RemoteTargetView(context)
    yield context, view, operations
    view.close()


@pytest.mark.parametrize("file_count", [None, 1, 3])
def test_picker_only_explains_shared_binding_for_multiple_files(binding_view, monkeypatch, file_count):
    context, view, _ = binding_view
    context.current_user = context.config.user_id = None
    context.project_sources = tuple(range(file_count or 0))

    def inspect_dialog(dialog):
        first = dialog.layout().itemAt(0).widget()
        if file_count == 3:
            assert first.text() == "一起打开的 3 个源文件会共用此 ParaTranz 项目。"
        else:
            assert first is dialog._search
        return 0

    monkeypatch.setattr(remote_target_view.ParaTranzTargetDialog, "exec", inspect_dialog)
    view.choose_target(file_desk_parent=view if file_count else None)


@pytest.mark.parametrize("confirm", ["button", "double_click"])
def test_open_picker_resumes_after_first_verified_account_and_binds(binding_view, monkeypatch, qapp, confirm):
    context, view, operations = binding_view
    context.current_user = context.config.user_id = None
    context.config.config_revision = 3
    request_accounts = []
    prefix = "同一工程的翻译项目" * 40
    projects = (ParaTranzProject(98, prefix + "正式版"), ParaTranzProject(99, prefix + "测试版"))
    monkeypatch.setattr(remote_target_dialog, "ApiWorker", _ControlledWorker)

    def from_config(config):
        def list_projects(*, uid, cancellation):
            request_accounts.append((config.user_id, uid))
            return projects

        return SimpleNamespace(list_projects=list_projects, close=lambda: None)

    def choose(dialog):
        assert not dialog._workers and not dialog._ok.isEnabled()
        assert "账号" in dialog._status.text()
        context.config.user_id = 7
        context.config.config_revision += 1
        context.current_user = {"id": 7}
        context.user_changed.emit(context.current_user)
        context.user_changed.emit(context.current_user)
        (load,) = dialog._workers
        load.result.emit(load.run_request())
        load.finish()
        dialog.show()
        qapp.processEvents()
        choices = dialog._list
        assert choices.count() == 2
        assert choices.property("tbTaskList") is True
        assert choices.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        assert choices.textElideMode() == Qt.TextElideMode.ElideMiddle
        assert dialog._ok.property("tbSemanticState") == "primary"
        for row, project in enumerate(projects):
            item = choices.item(row)
            assert choices.visualItemRect(item).width() == choices.viewport().width()
            assert item.toolTip() == f"{project.name}  ·  #{project.project_id}"
        choices.setCurrentRow(0)
        choices.clearSelection()
        assert choices.currentRow() == 0 and not dialog._ok.isEnabled()
        assert dialog.selected_project() is None
        dialog.accept()
        assert not dialog._workers
        choices.setCurrentRow(1)
        if confirm == "button":
            dialog._ok.click()
        else:
            point = choices.visualItemRect(choices.item(1)).center()
            QTest.mouseClick(choices.viewport(), Qt.MouseButton.LeftButton, pos=point)
            QTest.mouseDClick(choices.viewport(), Qt.MouseButton.LeftButton, pos=point)
        (verify,) = dialog._workers
        verify.result.emit(verify.run_request())
        verify.finish()
        return dialog.result()

    monkeypatch.setattr(remote_target_dialog.ParaTranzService, "from_config", from_config)
    monkeypatch.setattr(remote_target_view.ParaTranzTargetDialog, "exec", choose)
    view.choose_target()
    assert [(binding.project_id, binding.account_user_id) for binding in operations] == [(99, 7)]
    assert operations[0].project_name == projects[1].name
    assert request_accounts == [(7, "my"), (7, "my")]


@pytest.mark.parametrize("change", ["cancelled", "replaced_config", "changed_token", "changed_endpoint", "reopened"])
def test_pending_picker_ignores_late_verification_after_context_changes(binding_view, monkeypatch, change):
    context, view, operations = binding_view
    context.current_user = context.config.user_id = None
    context.project_open_generation = 1
    _ControlledWorker.instances.clear()
    monkeypatch.setattr(remote_target_dialog, "ApiWorker", _ControlledWorker)
    dialog = remote_target_view.ParaTranzTargetDialog(
        context, view._catalog, 0, binding_selection=remote_target_view.BindingSelection.capture(context)
    )
    if change == "cancelled":
        dialog.reject()
    elif change == "replaced_config":
        context.config = SimpleNamespace(**vars(context.config))
        context.config_changed.emit(context.config)
    elif change == "changed_token":
        context.config.token = "updated"
    elif change == "changed_endpoint":
        context.config.base_url = "https://example.com"
    else:
        context.project_open_generation += 1
    context.config.user_id = 7
    context.current_user = {"id": 7}
    context.user_changed.emit(context.current_user)
    assert not _ControlledWorker.instances and not dialog._ok.isEnabled()
    assert not operations
    dialog.reject()
    dialog.deleteLater()


@pytest.mark.parametrize("change", ["other_project", "closed_project", "switched_back", "opening", "failed_view"])
def test_picker_does_not_bind_after_local_project_context_changes(binding_view, monkeypatch, change):
    context, view, operations = binding_view
    messages = []

    def choose():
        if change == "other_project":
            context.active_project_id = "another-project"
        elif change == "closed_project":
            context.active_project_id = None
        elif change == "switched_back":
            context.active_project_id = "another-project"
            context.project_changed.emit()
            context.active_project_id = "local-project"
        elif change == "opening":
            context.project_opening = True
        else:
            context.project_view_failed = True
        context.project_changed.emit()
        return 1

    monkeypatch.setattr(
        remote_target_view,
        "ParaTranzTargetDialog",
        lambda *_, **kwargs: SimpleNamespace(
            exec=choose,
            verified_project=ParaTranzProject(99, "选择的项目"),
            target_context=("https://paratranz.cn", 7, 0),
        ),
    )
    monkeypatch.setattr(remote_target_view.QMessageBox, "warning", lambda _parent, title, _text: messages.append(title))
    view.choose_target()
    assert operations == []
    assert messages == ["工程已变化"]


@pytest.mark.parametrize("change", ["account", "endpoint", "configuration"])
def test_picker_preserves_account_and_endpoint_change_guard(binding_view, monkeypatch, change):
    context, view, operations = binding_view
    messages = []

    def choose():
        if change == "account":
            context.current_user = {"id": 8}
        elif change == "endpoint":
            context.config.base_url = "https://example.com"
        else:
            context.config_changed.emit(context.config)
        return 1

    monkeypatch.setattr(
        remote_target_view,
        "ParaTranzTargetDialog",
        lambda *_, **kwargs: SimpleNamespace(
            exec=choose,
            verified_project=ParaTranzProject(99, "选择的项目"),
            target_context=("https://paratranz.cn", 7, 0),
        ),
    )
    monkeypatch.setattr(remote_target_view.QMessageBox, "warning", lambda _parent, title, _text: messages.append(title))
    view.choose_target()
    assert operations == []
    assert messages == ["配置已变化"]


@pytest.mark.parametrize("unavailable", ["no_project", "opening", "failed_view"])
def test_binding_actions_require_available_local_project(binding_view, monkeypatch, unavailable):
    context, view, operations = binding_view
    if unavailable == "no_project":
        context.active_project_id = None
    elif unavailable == "opening":
        context.project_opening = True
    else:
        context.project_view_failed = True
    view.refresh()
    monkeypatch.setattr(
        remote_target_view, "ParaTranzTargetDialog", lambda *_: pytest.fail("不可用工程不能打开绑定窗口")
    )
    assert not view._choose.isEnabled()
    assert not view._clear.isEnabled()
    view.choose_target()
    view.clear_target()
    assert operations == []


@pytest.fixture
def verified_picker(monkeypatch):
    monkeypatch.setattr(
        remote_target_view,
        "ParaTranzTargetDialog",
        lambda *_, **kwargs: SimpleNamespace(
            exec=lambda: 1,
            verified_project=ParaTranzProject(99, "选择的项目"),
            target_context=("https://paratranz.cn", 7, 0),
            binding_selection=kwargs["binding_selection"],
        ),
    )


def test_inline_binding_and_overflow_clear_use_existing_local_commands_once(binding_view, verified_picker):
    context, view, operations = binding_view
    signals = []
    view.binding_changed.connect(lambda: signals.append(True))
    view._choose.click()
    assert len(operations) == 1
    binding = operations[0]
    assert binding.project_id == 99
    assert binding.project_name == "选择的项目"
    assert binding.account_user_id == context.current_user["id"]
    assert signals == [True]
    view._more.menu().actions()[0].trigger()
    assert operations == [binding, "clear"]
    assert signals == [True, True]


@pytest.mark.parametrize("action", ["choose_target", "clear_target"])
@pytest.mark.parametrize("failure", [RuntimeError, ValueError, "UNKNOWN", "PERMISSION_DENIED"])
def test_binding_failure_reports_only_reviewed_guidance(
    binding_view, verified_picker, monkeypatch, caplog, action, failure
):
    context, view, _ = binding_view
    errors = []
    monkeypatch.setattr(remote_target_view.QMessageBox, "critical", lambda *args: errors.append(args[-1]))
    view.binding_changed.connect(lambda: errors.append("unexpected success"))

    def failed(*_args):
        if isinstance(failure, str):
            return SimpleNamespace(is_success=False, diagnostics=(Diagnostic(failure, "internal detail"),))
        raise failure("internal detail")

    context.set_paratranz_binding = context.clear_paratranz_binding = failed
    getattr(view, action)()
    expected = "权限" if failure == "PERMISSION_DENIED" else "同步目标"
    assert len(errors) == 1 and expected in errors[0] and "internal detail" not in errors[0]
    assert "internal detail" in caplog.text


@pytest.mark.parametrize("invalid", ["endpoint", "account"])
def test_picker_distinguishes_invalid_configuration_from_account_change(binding_view, monkeypatch, caplog, invalid):
    context, view, operations = binding_view
    warnings = []
    monkeypatch.setattr(remote_target_view.QMessageBox, "warning", lambda *args: warnings.append(args[-1]))
    if invalid == "endpoint":
        context.config.base_url = ""
    else:
        context.current_user = {"id": 8}
    view.choose_target()
    assert not operations
    if invalid == "endpoint":
        assert warnings == ["请检查 ParaTranz 连接设置后再选择同步目标。"]
        assert "endpoint must not be empty" in caplog.text
    else:
        assert warnings == ["ParaTranz 当前账号和连接账号不一致，请重新验证连接。"]


def test_open_binding_menu_closes_when_local_project_changes(binding_view, qapp):
    context, view, operations = binding_view
    view.show()
    menu = view._more.menu()
    menu.popup(view._more.mapToGlobal(view._more.rect().bottomLeft()))
    qapp.processEvents()
    assert menu.isVisible()
    context.active_project_id = "another-project"
    context.project_changed.emit()
    qapp.processEvents()
    assert not menu.isVisible()
    assert operations == []
