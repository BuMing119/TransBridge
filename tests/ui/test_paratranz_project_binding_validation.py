from __future__ import annotations

from types import SimpleNamespace

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QListWidgetItem
import pytest

from transbridge.application.contracts import Diagnostic
from transbridge.application.ports.paratranz import ParaTranzProject
from transbridge.paratranz.project_catalog import ParaTranzProjectCatalog
from transbridge.paratranz.service import ParaTranzService
import transbridge.ui.paratranz.project_panel as project_panel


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

    def __init__(self, fn, *args, **kwargs) -> None:
        del args, kwargs
        self._fn = fn
        self.result = _Signal()
        self.error = _Signal()
        self.finished = _Signal()
        self.deleted = False
        self.instances.append(self)

    def start(self) -> None:
        pass

    def deleteLater(self) -> None:  # noqa: N802 - QObject compatibility
        self.deleted = True

    def complete(self) -> None:
        self.result.emit(self._fn())
        self.finished.emit()


class _Context:
    def __init__(self) -> None:
        self.config = SimpleNamespace(token="", base_url="https://paratranz.cn", user_id=7)
        self.current_user = {"id": 7}
        self.active_project_id = "local-project"
        self.project_revision = 3
        self.current_project = None
        self.mine_project_ids = set()
        self.config_changed = _Signal()
        self.project_list_changed = _Signal()
        self.bindings = []

    def set_paratranz_binding(self, binding):
        self.bindings.append(binding)
        return SimpleNamespace(is_success=True, diagnostics=())


class _Service:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _Catalog(ParaTranzProjectCatalog):
    def __init__(self, projects) -> None:
        self.projects = tuple(projects)

    def list_my_projects(self, _service, _key, *, refresh=False, cancellation=None):
        assert refresh is True
        return SimpleNamespace(projects=self.projects)

    def clear(self) -> None:
        pass


def _panel(monkeypatch, projects):
    _ControlledWorker.instances.clear()
    monkeypatch.setattr(project_panel, "ApiWorker", _ControlledWorker)
    context = _Context()
    panel = project_panel.ProjectListPanel(context)
    context.config.token = "configured"
    service = _Service()
    monkeypatch.setattr(ParaTranzService, "from_config", lambda _config: service)
    panel._catalog = _Catalog(projects)
    item = QListWidgetItem("Remote")
    item.setData(Qt.ItemDataRole.UserRole, {"id": 42, "name": "Remote"})
    panel._list.addItem(item)
    panel._list.setCurrentItem(item)
    return panel, context, service


def test_project_list_shows_remote_member_count_including_zero(qapp, monkeypatch):
    panel, _, _ = _panel(monkeypatch, ())
    try:
        panel._all_projects = [
            {"id": 17, "name": "Empty", "members": 0, "total": 900},
            {"id": 18, "name": "Unknown", "total": 7},
        ]
        panel._apply_filter()
        assert panel._list.item(0).toolTip().endswith("成员数: 0")
        assert panel._list.item(1).toolTip().endswith("成员数: ?")
    finally:
        panel.close()
        panel.deleteLater()


def test_binding_waits_for_async_membership_validation_and_closes_service(qapp, monkeypatch) -> None:
    infos = []
    warnings = []
    monkeypatch.setattr(project_panel.QMessageBox, "information", lambda *_args: infos.append(_args))
    monkeypatch.setattr(project_panel.QMessageBox, "warning", lambda *_args: warnings.append(_args))
    panel, context, service = _panel(monkeypatch, (ParaTranzProject(42, "Remote Member"),))

    panel._bind_selected_project()

    assert context.bindings == []
    assert panel._list.isEnabled() is False
    worker = _ControlledWorker.instances[-1]
    worker.complete()

    assert service.closed is True
    assert len(context.bindings) == 1
    assert context.bindings[0].project_name == "Remote Member"
    assert context.bindings[0].validated_at is not None
    assert panel._list.isEnabled() is True
    assert worker.deleted is True
    assert infos and not warnings
    panel.deleteLater()
    qapp.processEvents()


def test_non_member_result_never_writes_binding(qapp, monkeypatch) -> None:
    warnings = []
    monkeypatch.setattr(project_panel.QMessageBox, "information", lambda *_args: None)
    monkeypatch.setattr(project_panel.QMessageBox, "warning", lambda *_args: warnings.append(_args))
    panel, context, service = _panel(monkeypatch, ())

    panel._bind_selected_project()
    _ControlledWorker.instances[-1].complete()

    assert service.closed is True
    assert context.bindings == []
    assert warnings and "不是所选项目的成员" in warnings[-1][2]
    panel.deleteLater()
    qapp.processEvents()


@pytest.mark.parametrize("failure", [RuntimeError, ValueError, "UNKNOWN", "PERMISSION_DENIED"])
def test_binding_failure_keeps_internal_diagnostics_out_of_dialog(qapp, monkeypatch, caplog, failure):
    errors = []
    monkeypatch.setattr(project_panel.QMessageBox, "critical", lambda *args: errors.append(args[-1]))
    monkeypatch.setattr(project_panel.QMessageBox, "warning", lambda *args: errors.append(args[-1]))
    panel, context, _service = _panel(monkeypatch, (ParaTranzProject(42, "Remote Member"),))

    def failed(_binding):
        if isinstance(failure, str):
            return SimpleNamespace(is_success=False, diagnostics=(Diagnostic(failure, "internal detail"),))
        raise failure("internal detail")

    context.set_paratranz_binding = failed
    panel._bind_selected_project()
    _ControlledWorker.instances[-1].complete()
    expected = "权限" if failure == "PERMISSION_DENIED" else "同步目标"
    assert len(errors) == 1 and expected in errors[0] and "internal detail" not in errors[0]
    assert "internal detail" in caplog.text
    assert panel._list.isEnabled()
    panel.deleteLater()
    qapp.processEvents()


def test_invalid_binding_settings_do_not_start_membership_check(qapp, monkeypatch, caplog):
    warnings = []
    monkeypatch.setattr(project_panel.QMessageBox, "warning", lambda *args: warnings.append(args[-1]))
    panel, context, _service = _panel(monkeypatch, ())
    context.config.base_url = ""
    panel._bind_selected_project()
    assert warnings == ["请检查 ParaTranz 连接设置后再选择同步目标。"]
    assert "endpoint must not be empty" in caplog.text
    assert not _ControlledWorker.instances and not context.bindings
    panel.deleteLater()
    qapp.processEvents()


def test_binding_keeps_local_project_change_guidance_after_membership_check(qapp, monkeypatch):
    warnings = []
    monkeypatch.setattr(project_panel.QMessageBox, "warning", lambda *args: warnings.append(args[-1]))
    panel, context, _service = _panel(monkeypatch, (ParaTranzProject(42, "Remote Member"),))
    panel._bind_selected_project()
    context.project_revision += 1
    _ControlledWorker.instances[-1].complete()
    assert warnings == ["当前本地工程在选择期间发生变化，请重新选择同步目标。"]
    assert not context.bindings and panel._list.isEnabled()
    panel.deleteLater()
    qapp.processEvents()
