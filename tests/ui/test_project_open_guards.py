"""Busy guards must return before any lifecycle lock or conflicting command."""

from types import SimpleNamespace

import pytest

from tests.ui.fixtures.save_window import SaveWindowHost
from transbridge.application.contracts import OperationResult
from transbridge.ui.coordinators.profile_variant_save import ProfileVariantSaveCoordinator
from transbridge.ui.coordinators.project_coordinator import ProjectCoordinator
from transbridge.ui.coordinators.project_dialogs import ProjectDialogs
from transbridge.ui.coordinators.project_management_coordinator import ProjectManagementCoordinator
from transbridge.ui.coordinators.project_text_encoding_coordinator import ProjectTextEncodingCoordinator
from transbridge.ui.coordinators.project_transfer_coordinator import ProjectTransferCoordinator
from transbridge.ui.coordinators.source_update_coordinator import SourceUpdateCoordinator
from transbridge.ui.coordinators.variant_coordinator import VariantCoordinator
from transbridge.ui.main_window import MainWindow
from transbridge.ui.shell.action_catalog import IntentId
from transbridge.ui.shell.intent_composition import ShellIntentComposition
from transbridge.ui.shell.intent_router import IntentDispatchResult
from transbridge.ui.shell.window_lifecycle import WindowLifecycle
from transbridge.ui.tools.ai_translator.task_recovery_prompt import TaskRecoveryDiscovery
from transbridge.ui.tools.ai_translator.task_registry import project_directory


@pytest.mark.parametrize(
    ("path", "message"),
    [(None, "暂时无法恢复上次打开的工程。"), ("demo.json", "暂时无法打开工程。")],
)
def test_missing_opener_reports_requested_startup_action(tmp_path, monkeypatch, path, message):
    monkeypatch.setattr("transbridge.ui.coordinators.project_coordinator.workspace_path", lambda: tmp_path / "ws.json")
    failures = []
    host = SimpleNamespace(
        context=SimpleNamespace(),
        current_project_opener=None,
        show_start_center_recovery_failed=lambda code, detail: failures.append((code, detail)),
    )
    ProjectCoordinator(host).init_workspace(initial_project_path=path)
    assert failures == [("PROJECT_OPENER_UNAVAILABLE", message)]


def test_missing_opener_reports_failure_and_finishes_manual_open_once():
    messages, outcomes = [], []
    host = SimpleNamespace(context=SimpleNamespace(), current_project_opener=None, show_message=messages.append)
    ProjectCoordinator(host).open_project_path("demo.json", on_finished=outcomes.append)
    assert outcomes == [False]
    assert messages == ["暂时无法打开工程。"]


def test_history_explains_why_it_cannot_open_for_active_version():
    host = SimpleNamespace(context=SimpleNamespace(active_version_identity=("project", "version")))
    dialogs = ProjectDialogs(host, dispatch=None, availability=None)
    assert dialogs.history_availability() == (False, "暂时无法查看当前翻译版本的历史还原点。")


def test_package_import_without_runtime_stops_before_reading_package():
    messages = []
    host = SimpleNamespace(runtime_context=None, show_message=messages.append)
    ProjectTransferCoordinator(host).import_transbridge("demo.transbridge")
    assert messages == ["暂时无法导入工程包。"]


@pytest.mark.parametrize("intent", [IntentId.PROJECT_OPEN, IntentId.PROJECT_SAVE, IntentId.TRANSLATION_AI])
def test_opening_rejects_conflicting_shell_commands(intent):
    called, messages = [], []
    shell = ShellIntentComposition.__new__(ShellIntentComposition)
    shell._host = SimpleNamespace(context=SimpleNamespace(project_opening=True), show_message=messages.append)
    shell.router = SimpleNamespace(dispatch=lambda *args, **kwargs: called.append(args))
    result = shell.dispatch(intent)
    assert not result.accepted
    assert messages and not called


@pytest.mark.parametrize("intent", [IntentId.APP_EXIT, IntentId.HELP_CONTEXT, IntentId.SETTINGS_APPEARANCE])
def test_opening_keeps_non_project_commands_available(intent):
    shell = ShellIntentComposition.__new__(ShellIntentComposition)
    shell._host = SimpleNamespace(context=SimpleNamespace(project_opening=True))
    shell.router = SimpleNamespace(dispatch=lambda action, *args, **kwargs: IntentDispatchResult(action, True))
    assert shell.dispatch(intent).accepted


def test_failed_view_allows_reopen_but_rejects_writing():
    shell = ShellIntentComposition.__new__(ShellIntentComposition)
    shell._host = SimpleNamespace(
        context=SimpleNamespace(project_opening=False, project_view_failed=True), show_message=lambda _: None
    )
    shell.router = SimpleNamespace(dispatch=lambda action, *args, **kwargs: IntentDispatchResult(action, True))
    assert shell.dispatch(IntentId.PROJECT_OPEN).accepted
    assert not shell.dispatch(IntentId.PROJECT_SAVE).accepted


def test_finished_worker_with_pending_install_still_blocks_foreground_and_save():
    host = SaveWindowHost(
        _ctx=SimpleNamespace(project_opening=True),
        _foreground_worker=None,
        _save_worker=None,
        _project_open_worker=SimpleNamespace(isRunning=lambda: False),
        show_message=lambda _: None,
    )
    assert not MainWindow.start_foreground_task(host, lambda: None, message="test")
    assert not MainWindow.save_current_project_async(host)


def test_source_update_and_recovery_avoid_querying_lifecycle_during_open():
    context = SimpleNamespace(project_opening=True)
    coordinator = SourceUpdateCoordinator(SimpleNamespace(context=context, show_message=lambda _: None))
    coordinator.start_current()  # No runtime exists: reaching the service would fail.
    assert project_directory(context, object(), object()) is None
    scheduled = []
    discovery = SimpleNamespace(
        registry=SimpleNamespace(ctx=context, shutting_down=False),
        worker=None,
        timer=SimpleNamespace(start=scheduled.append),
    )
    TaskRecoveryDiscovery.discover(discovery)
    assert scheduled == [100]


def test_close_waits_until_gui_installation_finishes(monkeypatch):
    scheduled = []
    monkeypatch.setattr(
        "transbridge.ui.shell.window_lifecycle.lifecycle.QTimer.singleShot",
        lambda interval, callback: scheduled.append(interval),
    )
    lifecycle = WindowLifecycle.__new__(WindowLifecycle)
    lifecycle._attempt_id = 1
    lifecycle._close_pending = True
    lifecycle._check_inline_drafts = lambda: True
    lifecycle._check_runtime_tasks = lambda: True
    lifecycle._input_guard = SimpleNamespace(suspend=lambda: None)
    lifecycle._host = SimpleNamespace(
        context=SimpleNamespace(project_opening=True),
        project_open_worker=SimpleNamespace(isRunning=lambda: False),
        workbench=SimpleNamespace(),
    )
    lifecycle.begin_background_close()
    assert scheduled == [100]


@pytest.mark.parametrize("state", ["project_opening", "project_view_failed"])
def test_cancelling_close_does_not_unlock_a_busy_or_failed_project_view(state):
    enabled = []
    lifecycle = WindowLifecycle.__new__(WindowLifecycle)
    lifecycle._attempt_id = 1
    lifecycle._progress = SimpleNamespace(hide=lambda: None)
    lifecycle._task_close = None
    lifecycle._recovery = SimpleNamespace(reset=lambda: None)
    lifecycle._input_guard = SimpleNamespace(resume=lambda: None)
    lifecycle.auto_saver = SimpleNamespace(start=lambda: None)
    lifecycle._host = SimpleNamespace(
        context=SimpleNamespace(**{state: True}),
        close_pending=True,
        workbench=SimpleNamespace(setEnabled=enabled.append, hide_step2_progress=lambda: None),
    )
    lifecycle._cancel_close()
    assert enabled == [False]
    assert not lifecycle._host.close_pending


@pytest.mark.parametrize("dirty", [False, True])
def test_failed_view_can_close_only_if_authoritative_state_is_clean(monkeypatch, dirty):
    callbacks, outcomes = [], []
    monkeypatch.setattr("transbridge.ui.main_window.QTimer.singleShot", lambda _, callback: callbacks.append(callback))
    host = SaveWindowHost(
        _ctx=SimpleNamespace(project_view_failed=True, dirty=dirty),
        _close_pending=True,
        show_message=lambda _: None,
    )
    assert MainWindow.save_current_project_async(host, on_finished=outcomes.append)
    assert not outcomes
    callbacks[0]()
    assert outcomes == [not dirty]


@pytest.mark.parametrize("outcome", ["newer", "reloaded", "changed_again", "failed", "recovery", "busy", "start_error"])
def test_legacy_restore_only_reloads_missing_view_once(outcome, monkeypatch):
    snapshot = SimpleNamespace(values={"project_id": "project", "variant_id": "variant"}, dirty=False)
    current = [snapshot]
    context = SimpleNamespace(slots={"old": object()}, project_view_failed=False, dirty=False)
    context.remove_slot = context.slots.pop
    tasks, messages, installed, recovered = [], [], [], []

    def launch(_run, **kwargs):
        if outcome == "busy":
            return False
        if before_start := kwargs.get("before_start"):
            before_start()
        tasks.append(kwargs["on_result"])
        if outcome == "start_error":
            kwargs["on_error"]("worker startup failed")
        return True

    host = SimpleNamespace(
        context=context,
        app_runtime=SimpleNamespace(
            use_cases=SimpleNamespace(resolve=lambda _: SimpleNamespace(snapshot=lambda: current[0]))
        ),
        current_project_opener=SimpleNamespace(),
        runtime_context=object(),
        start_foreground_task=launch,
        show_message=lambda text, **_: messages.append(text),
    )
    coordinator = ProjectCoordinator(host)
    monkeypatch.setattr(coordinator, "_restore_plugin_sources", lambda *_: installed.append(True))
    monkeypatch.setattr(
        "transbridge.ui.coordinators.project_open_operation.ProjectOpenOperation.show_recovery",
        lambda _, recovery: recovered.append(recovery),
        raising=False,
    )
    product = SimpleNamespace(recovery=None, sources=(), hydrations=())
    prepared = SimpleNamespace(is_success=True, value=product, diagnostics=())
    coordinator.restore_active_sources()
    if outcome == "busy":
        assert context.project_view_failed and "old" in context.slots and not tasks
        return
    assert not context.slots
    if outcome == "start_error":
        assert context.project_view_failed and len(tasks) == 2 and len(messages) == 1
        return
    current[0] = SimpleNamespace(**vars(snapshot), revision=2)
    if outcome == "newer":
        context.slots["newer"] = object()
    tasks[0](prepared)
    if outcome == "newer":
        assert not messages and not installed and len(tasks) == 1 and "newer" in context.slots
        return
    assert not messages and len(tasks) == 2
    if outcome == "changed_again":
        current[0] = SimpleNamespace(**vars(snapshot), revision=3)
    if outcome == "failed":
        prepared.is_success = False
    if outcome == "recovery":
        product.recovery = object()
    tasks[1](prepared)
    assert len(tasks) == 2
    assert bool(installed) is (outcome == "reloaded")
    assert bool(messages) is (outcome in {"failed", "changed_again"})
    assert bool(recovered) is (outcome == "recovery")
    assert context.project_view_failed is (outcome != "reloaded")


@pytest.mark.parametrize("operation", ["management", "text", "variant", "profile", "snapshot"])
def test_project_failure_shows_one_actionable_message(monkeypatch, operation):
    from PyQt6.QtWidgets import QMessageBox

    messages = []
    host = SimpleNamespace(
        show_message=lambda text, **_: messages.append(text),
        workbench=SimpleNamespace(project_bar=SimpleNamespace(refresh=lambda: None)),
    )
    monkeypatch.setattr(QMessageBox, "warning", lambda _host, _title, text: messages.append(text))
    result = OperationResult.from_exception(PermissionError("raw technical detail"))
    if operation == "management":
        ProjectManagementCoordinator(host)._finish_delete(result, "Demo")
    elif operation == "text":
        encoding = ProjectTextEncodingCoordinator(host)
        encoding._error(encoding._diagnostics(result))
    elif operation == "variant":
        VariantCoordinator(host)._finish_v2_variant_operation(result, success_message="已保存", reload_source=True)
    elif operation == "profile":
        ProfileVariantSaveCoordinator(host)._failed(result)
    else:
        ProjectTransferCoordinator(host)._finish(result, "已保存")
    assert len(messages) == 1
    assert "权限" in messages[0] and "PERMISSION_DENIED" not in messages[0] and "raw technical" not in messages[0]
