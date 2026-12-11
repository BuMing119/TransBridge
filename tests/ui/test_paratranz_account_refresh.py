from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

from PyQt6.QtTest import QSignalSpy
from PyQt6.QtWidgets import QApplication, QMessageBox
import pytest

from tests.paratranz.test_credentials_security import MemoryStore
from transbridge.config.paratranz import ParatranzConfig
from transbridge.paratranz.api.paratranz_project_api import ParatranzProjectAPI
from transbridge.paratranz.project_binding import BindingSelection
from transbridge.paratranz.project_catalog import ParaTranzProjectCatalog
from transbridge.ui.context import AppContext
from transbridge.ui.paratranz import terms_tab
from transbridge.ui.paratranz.widget import ParaTranzWidget
from transbridge.ui.settings.draft import SettingsConfigDraft
from transbridge.ui.shell import tool_windows
from transbridge.ui.workers import ApiWorker, get_http_error_bus


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("change", ["token", "endpoint", "disconnect"])
def test_connection_change_drops_old_identity_before_binding(qapp, tmp_path, monkeypatch, change):
    store = MemoryStore()
    config = ParatranzConfig(
        token="old-token", user_id=7, environment={}, credential_store=store, config_path=tmp_path / "ui.ini"
    )
    monkeypatch.setattr(ParatranzConfig, "create_or_load", lambda: config)
    monkeypatch.setattr(ApiWorker, "start", lambda self: None)
    context = AppContext()
    local_binding = {"project_id": 21, "account_user_id": 7}
    context._project_view.state = replace(context._project_view.state, project_id="local", binding=local_binding)
    context.current_user = {"id": 7}
    widget = ParaTranzWidget(context)
    panel = widget._project_panel
    project = {"id": 21, "name": "Old project", "uid": 7}
    panel._on_projects_loaded([project], is_mine=True)
    panel._list.setCurrentRow(0)
    old_terms = widget._terms._workers[-1]
    widget._terms._on_loaded([{"id": 9, "term": "Old term"}], 1)
    widget._terms._table.selectRow(0)
    assert widget._terms._history_btn.isEnabled()
    monkeypatch.setattr(terms_tab, "confirm_cloud_removal", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    terms_api = Mock()
    monkeypatch.setattr(terms_tab, "ParatranzTermsAPI", terms_api)
    widget._terms._del_btn.click()
    queued_edit = widget._terms._workers[-1]
    panel.load_projects()
    old_list = panel._workers[-1]
    host = SimpleNamespace(
        ui_foundation=SimpleNamespace(theme=None, config=None, registry=None, locale=None),
        context=context,
        workers=[],
        show_message=Mock(),
    )
    windows = tool_windows.ToolWindows(host)

    class Dialog:
        def __init__(self, *args, paratranz_config, on_paratranz_saved, **kwargs):
            self.settings = SettingsConfigDraft(
                paratranz_config=paratranz_config, on_paratranz_saved=on_paratranz_saved
            )

        def exec(self):
            draft = self.settings.paratranz
            if change == "token":
                draft.replacement_token = "new-token"
            elif change == "endpoint":
                draft.base_url = "https://example.invalid/api"
            else:
                draft.disconnect_requested = True
            assert self.settings.save().saved

    monkeypatch.setattr("transbridge.ui.settings_dialog.SettingsDialog", Dialog)
    monkeypatch.setattr("transbridge.config.llm.LLMConfig.load_from_file", lambda: None)
    monkeypatch.setattr(tool_windows, "_fetch_current_user", Mock(side_effect=RuntimeError("API Error 401: expired")))
    auth_errors = QSignalSpy(get_http_error_bus().http_error)
    windows.load_current_user()
    old_worker = host.workers[0]
    windows.show_ui_settings("paratranz")
    queued_edit.run()
    terms_api.assert_called_once_with(token="old-token", config=config)
    terms_api.return_value.delete_term.assert_called_once_with(21, 9)
    old_worker.result.emit({"id": 7})
    old_worker.run()
    assert len(auth_errors) == 0
    host.show_message.assert_not_called()
    old_list.result.emit([project])
    old_terms.result.emit({"results": [{"id": 9, "term": "Late result"}]})
    assert panel._list.count() == 0
    assert context.current_project is None and not context.mine_project_ids
    assert widget._content.currentWidget() is widget._empty
    assert widget._terms._table.rowCount() == 0 and not widget._terms._history_btn.isEnabled()
    assert context.paratranz_binding == local_binding
    assert context.current_user is None
    assert context.config.user_id is None
    assert (config.token, config.base_url, config.user_id) == ("old-token", ParatranzConfig.DEFAULT_BASE_URL, 7)
    widget.close()
    if change == "disconnect":
        assert len(host.workers) == 1
        return

    assert len(host.workers) == 2
    host.workers[1].result.emit({"id": 19})
    assert context.current_user == {"id": 19}
    reloaded = ParatranzConfig.load_from_file(config_path=tmp_path / "ui.ini", environment={}, credential_store=store)
    assert reloaded.user_id == 19

    def projects(self, method, path, *, params, **kwargs):
        assert (method, path, params["uid"]) == ("GET", "/projects", 19)
        return [{"id": 42, "name": "Member project"}]

    monkeypatch.setattr(ParatranzProjectAPI, "_request", projects)
    selection = BindingSelection.capture(context)
    member = selection.member_project(ParaTranzProjectCatalog(), 42)
    context.set_paratranz_binding = lambda binding: binding
    binding = selection.bind(context, member)
    assert (binding.project_id, binding.account_user_id) == (42, 19)


def test_settings_save_preserves_account_verified_after_dialog_opened(tmp_path):
    store = MemoryStore()
    path = tmp_path / "ui.ini"
    config = ParatranzConfig(token="token", environment={}, credential_store=store, config_path=path)
    settings = SettingsConfigDraft(paratranz_config=config)
    config.user_id = 19
    settings.paratranz.timeout = 15

    assert settings.save().saved
    assert ParatranzConfig.load_from_file(config_path=path, environment={}, credential_store=store).user_id == 19


def test_timeout_only_keeps_browsed_project_and_permissions(qapp, tmp_path, monkeypatch):
    config = ParatranzConfig(
        token="token", user_id=7, environment={}, credential_store=MemoryStore(), config_path=tmp_path / "ui.ini"
    )
    monkeypatch.setattr(ParatranzConfig, "create_or_load", lambda: config)
    context = AppContext()
    context.current_user = {"id": 7}
    context.current_project = {"id": 21, "name": "Current"}
    context.mine_project_ids = {21}
    selection_changed = Mock()
    context.project_selected.connect(selection_changed)
    settings = SettingsConfigDraft(
        paratranz_config=config, on_paratranz_saved=lambda saved: setattr(context, "config", saved)
    )
    settings.paratranz.timeout = 45
    assert settings.save().saved
    assert context.config.timeout == 45
    assert context.current_project["id"] == 21 and context.current_user["id"] == 7
    assert context.mine_project_ids == {21}
    selection_changed.assert_not_called()


def test_connection_change_clears_the_whole_browsing_state_before_first_notification(qapp, monkeypatch):
    config = SimpleNamespace(base_url="old.example", token="old", user_id=7)
    monkeypatch.setattr(ParatranzConfig, "create_or_load", lambda: config)
    context = AppContext()
    context.current_user = {"id": 7}
    context.current_project = {"id": 21, "uid": 7}
    context.mine_project_ids = {21}
    observed = []
    context.project_selected.connect(
        lambda value: observed.append((value, context.current_user, set(context.mine_project_ids), context.is_admin()))
    )
    context.config = SimpleNamespace(base_url="new.example", token="new", user_id=8)
    assert observed == [(None, None, set(), False)]
    context.update_paratranz_members(21, [{"uid": 7, "permission": 3}])
    assert context.current_project is None


def test_verification_discovering_another_account_invalidates_old_permissions(qapp, tmp_path, monkeypatch):
    config = ParatranzConfig(
        token="token", user_id=7, environment={}, credential_store=MemoryStore(), config_path=tmp_path / "ui.ini"
    )
    monkeypatch.setattr(ParatranzConfig, "create_or_load", lambda: config)
    monkeypatch.setattr(ApiWorker, "start", lambda self: None)
    context = AppContext()
    context.current_user = {"id": 7}
    context.current_project = {"id": 21}
    context.mine_project_ids = {21}
    host = SimpleNamespace(context=context, workers=[], show_message=Mock())
    windows = tool_windows.ToolWindows(host)
    settings = SettingsConfigDraft(
        paratranz_config=config, on_paratranz_saved=lambda saved: setattr(context, "config", saved)
    )
    windows.load_current_user()
    host.workers[0].result.emit({"id": 19})
    settings.paratranz.timeout = 45
    assert settings.save().saved
    assert context.current_user == {"id": 19}
    assert context.config.user_id == 19
    assert context.current_project is None and not context.mine_project_ids
