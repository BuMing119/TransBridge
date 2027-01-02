# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""External agent conversations share a live window, never its other conversations' grants."""

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from time import monotonic, sleep
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from PyQt6.QtGui import QAction, QDesktopServices
from PyQt6.QtWidgets import QPushButton, QToolButton
import pytest

from tests.integration.gui.test_project_paged_workbench import _application, _begin_open, _wait_until, _workbench
from tests.integration.workbench_api.test_desktop_connection import _require_logon_credentials, _retired
from tests.integration.workbench_api.test_window_projects import _navigate, _run, _snapshot
from tests.integration.workbench_api.test_workbench_scripts import _sample_project, run_script
from tests.plugin_fixtures import write_plugin
from transbridge import sdk as tb
from transbridge.application.contracts import RequestContext
from transbridge.bootstrap import build_runtime
from transbridge.config.llm import LLMConfig
from transbridge.config.paratranz import ParatranzConfig
from transbridge.config.paratranz_credentials import UnavailableCredentialStore
from transbridge.infra.workbench_ipc.discovery import revoke
from transbridge.sdk import _auto, _discovery
from transbridge.ui.app import create_workbench_context
from transbridge.ui.coordinators import agent_workspace, codex_launch, workbench_bridge
from transbridge.ui.coordinators.workbench_bridge import WorkbenchBridge
from transbridge.ui.main_window import MainWindow
from transbridge.ui.shell.action_catalog import IntentId
from transbridge.ui.shell.agent_connection_dialog import AgentConnectionDialog

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows desktop connection")]


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    _require_logon_credentials()
    local = tmp_path / "local"
    local.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setattr(_discovery, "_local_data", lambda: local)
    monkeypatch.setattr(agent_workspace, "documents_directory", lambda: tmp_path / "Documents")
    monkeypatch.setattr(agent_workspace, "location_directory", lambda: tmp_path / "locations")
    monkeypatch.setattr("transbridge.config.paths.default_data_path", lambda: tmp_path / "settings")
    monkeypatch.setattr("transbridge.ui.shell.window_lifecycle.WindowLifecycle.restore_state", lambda _: None)
    monkeypatch.setattr("transbridge.ui.coordinators.project_coordinator.workspace_path", lambda: tmp_path / "ws.json")
    attempts = []

    def offline(*_args, **_kwargs):
        attempts.append(True)
        raise AssertionError("Only local Windows named pipes are allowed")

    monkeypatch.setattr(socket, "getaddrinfo", offline)
    monkeypatch.setattr(socket.socket, "connect", offline)
    qt = _application(monkeypatch)
    config = ParatranzConfig(environment={}, credential_store=UnavailableCredentialStore())
    monkeypatch.setattr(ParatranzConfig, "create_or_load", lambda: config)
    monkeypatch.setattr(LLMConfig, "load_from_file", lambda **_: LLMConfig())
    runtime = build_runtime({
        "persistence_v2_root": tmp_path / "projects",
        "ui_config_path": tmp_path / "config.ini",
        "translation_memory_root": tmp_path / "dictionary",
    })
    context = RequestContext("gui:main-window", run_id="offline", permissions=frozenset({"gui"}))
    window = MainWindow(
        app_context=create_workbench_context(runtime, context), runtime=runtime, runtime_context=context
    )
    window.show()
    window._window_lifecycle.auto_saver.stop()
    bridge = window.workbench_bridge
    launches = []
    try:
        _wait_until(qt, lambda: window.project_open_worker is None)
        assert not window.context.active_project_id
        yield qt, bridge, launches
    finally:
        bridge.close()
        _wait_until(qt, lambda: window.project_open_worker is None and window.save_worker is None)
        window.tool_windows.dispose()
        window.context.close_projection()
        window.status_presenter.close()
        window._window_lifecycle._close_ready = True
        window.close()
        window.deleteLater()
        runtime.close()
        qt.processEvents()
        try:
            _wait_until(qt, lambda: not _discovery.window_ids() and all(_retired(launch) for launch in launches))
        except AssertionError:
            for identifier in _discovery.window_ids():
                revoke(identifier, window=True)
            for launch in launches:
                if not _retired(launch):
                    revoke(launch)
            raise
        assert not attempts


def _offer():
    from transbridge.sdk._rendezvous import discover

    deadline = monotonic() + 6
    while monotonic() < deadline:
        windows = discover()
        if windows:
            (window,) = windows
            if not window["error"]:
                assert window["window_id"] and window["ticket"]
                return window
        sleep(0.03)
    pytest.fail("The isolated window did not become available")


def _issue(window, launches):
    from transbridge.sdk._rendezvous import request_session

    launch = request_session(window)
    launches.append(launch)
    return launch


def test_uninitialized_window_is_not_advertised(desktop):
    from transbridge.sdk._rendezvous import discover

    qt, bridge, _ = desktop
    assert agent_workspace.initialized_workspace() is None
    bridge.enable_discovery()

    def check():
        # Give the asynchronous listener a chance to publish before accepting a negative result.
        deadline = monotonic() + 0.6
        while monotonic() < deadline:
            assert discover() == []
            sleep(0.03)

    run_script(qt, check)
    assert agent_workspace.initialized_workspace() is None


def test_view_menu_opens_codex_and_reuses_button_session_without_affecting_other_chats(desktop, tmp_path, monkeypatch):
    qt, bridge, launches = desktop
    window = bridge.parent()
    urls = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: urls.append(url) or True)
    assert agent_workspace.initialized_workspace() is None
    bridge.enable_discovery()
    action = next(item for item in window.findChildren(QAction) if item.data() == IntentId.CONNECT_AGENT.value)
    assert action.isEnabled() and action.isVisible()
    action.trigger()
    action.trigger()
    (dialog,) = window.findChildren(AgentConnectionDialog)
    assert agent_workspace.initialized_workspace() is None
    assert not urls and not bridge.active
    codex = next(item for item in dialog.findChildren(QToolButton) if item.text() == "Codex")
    codex.click()
    _wait_until(qt, lambda: len(urls) == 1)
    assert not dialog.isVisible() and urls[0].scheme() == "codex" and bridge.active
    directory = agent_workspace.initialized_workspace()
    assert directory and not (directory / "knowledge").exists()
    assert parse_qs(urlsplit(bytes(urls[0].toEncoded()).decode("ascii")).query)["path"] == [str(directory)]
    selector = run_script(qt, _offer)["window_id"]
    assert all(selector not in path.read_text(encoding="utf-8") for path in directory.rglob("*.md"))
    probe = Path(__file__).with_name("_auto_process.py")
    namespace = uuid4().hex

    def connect():
        result = subprocess.run(
            [sys.executable, "-I", probe, tmp_path, namespace, "--auto", "--window", selector],
            cwd=directory,
            capture_output=True,
            timeout=20,
        )
        assert result.returncode == 0, (result.stderr, result.stdout)
        response = json.loads(result.stdout)
        assert response["window_id"] == selector and response["project_id"] is None
        launches.append(response["launch_id"])
        return response["launch_id"]

    first = run_script(qt, connect, timeout=25)
    button = window.findChild(QPushButton, "startOpenInCodex")
    second = run_script(qt, connect, timeout=25)
    assert first != second and bridge.active
    button.click()
    _wait_until(qt, lambda: len(urls) == 2)

    def verify():
        for launch in (first, second):
            with tb.connect(launch) as client:
                assert not _snapshot(client).project_id

    run_script(qt, verify)


def test_discovery_repairs_missing_guide_only_in_an_initialized_workspace(desktop):
    qt, bridge, launches = desktop
    workspace = codex_launch.prepare_launch(None, uuid4().hex, None).directory
    guide = workspace / "guides" / "CONNECT.md"
    original = guide.read_bytes()
    guide.unlink()
    assert agent_workspace.initialized_workspace() is None
    bridge.enable_discovery()
    run_script(qt, lambda: _issue(_offer(), launches))
    assert guide.read_bytes() == original and agent_workspace.initialized_workspace() == workspace
    assert not bridge.active


def test_button_and_automatic_sessions_keep_distinct_tasks_references_and_undo(desktop, tmp_path):
    qt, bridge, launches = desktop
    plugin = write_plugin(tmp_path / "Guard.esp", [(0x800, "Guard", "Watchman")])
    # Simulate setup on a previous run. This window has never started a button session.
    workspace = codex_launch.prepare_launch(None, uuid4().hex, None).directory
    assert agent_workspace.initialized_workspace() == workspace
    bridge.enable_discovery()

    def edit():
        first = _issue(_offer(), launches)
        with tb.connect(first) as app:
            project = _navigate(app, _snapshot(app), "project.create", name="Tower", variant_name="Draft")
            _run(app, project, "sources.register", path=str(plugin))
            state = _snapshot(app, wait_for_rows=True)
            _run(app, state, "project.state", identifier="shared")
            with app.data.entries.scan(scope="source") as rows:
                (entry,) = rows
            app.ops.workbench.select([entry.ref], expected_view=state.view_revision).wait()
            scope = app.context.capture_selection(for_edit=True)
            (row,) = scope.entries()
            change = tb.TranslationEdit(row.ref, translation="守卫")
            assert app.ops.translation.apply(scope, [change], operation_id="edit").status == "staged"
            return first, state

    first, original = run_script(qt, edit, timeout=30)
    button = bridge.start()
    launches.append(button)
    _wait_until(qt, lambda: bridge.status == "等待连接")
    handoff = codex_launch.prepare_launch(original.project_id, button, "Tower", variant="Draft", source=plugin.name)
    assert handoff.directory == workspace

    def compare():
        offer = _offer()
        assert offer["project_id"] == original.project_id and offer["variant_id"] == original.variant_id
        assert (offer["project"], offer["variant"], offer["source"]) == ("Tower", "Draft", plugin.name)
        second = _issue(offer, launches)
        assert len({first, second, button}) == 3
        with tb.connect(first) as owner, tb.connect(second) as other, tb.connect(button) as manual:
            assert _snapshot(owner).project_id == original.project_id
            with owner.data.entries.scan(scope="source") as rows:
                (owned,) = rows
            for client in (other, manual):
                current = _snapshot(client, wait_for_rows=True)
                assert current.project_id == original.project_id
                with pytest.raises(tb.WorkbenchError, match="TASK_NOT_FOUND"):
                    client.ops.tasks.status("shared")
                with pytest.raises(tb.WorkbenchError, match="SCOPE_DENIED"):
                    client.data.entries.read([owned.ref])
                with pytest.raises(tb.WorkbenchError, match="OPERATION_NOT_FOUND"):
                    client.ops.history.undo("edit")
                with client.data.entries.scan(scope="source") as rows:
                    (row,) = rows
                assert row.translation == "守卫"
                assert _run(client, current, "project.list", identifier="shared").total == 1
            assert owner.ops.tasks.status("shared").result.project_id == original.project_id
            assert owner.ops.history.undo("edit").status == "staged"
            with other.data.entries.scan(scope="source") as rows:
                (restored,) = rows
            assert restored.translation == ""
        return second

    second = run_script(qt, compare, timeout=30)
    replacement = bridge.start()
    launches.append(replacement)
    _wait_until(qt, lambda: bridge.status == "等待连接" and _retired(button))

    def reconnect():
        for launch in (first, second, replacement):
            with tb.connect(launch) as client:
                assert _snapshot(client).project_id == original.project_id

    run_script(qt, reconnect)


def test_full_automatic_session_pool_preserves_the_original_chat_and_button(desktop, monkeypatch):
    qt, bridge, launches = desktop
    monkeypatch.setattr(workbench_bridge, "_MAX_AUTO_SESSIONS", 1)
    codex_launch.prepare_launch(None, uuid4().hex, None)
    bridge.enable_discovery()

    def claim():
        existing = _issue(_offer(), launches)
        with pytest.raises(tb.WorkbenchError, match="LIMIT_EXCEEDED"):
            _issue(_offer(), launches)
        return existing

    original = run_script(qt, claim)
    button = bridge.start()
    launches.append(button)
    _wait_until(qt, lambda: bridge.status == "等待连接")

    def verify():
        with tb.connect(original) as earlier, tb.connect(button) as manual:
            assert _snapshot(earlier).target_id != _snapshot(manual).target_id

    run_script(qt, verify)


def test_idle_pipe_is_reused_without_losing_grant_or_receipts(desktop, monkeypatch):
    qt, bridge, launches = desktop
    monkeypatch.setattr(workbench_bridge, "_MAX_AUTO_SESSIONS", 1)
    codex_launch.prepare_launch(None, uuid4().hex, None)
    bridge.enable_discovery()

    def exercise():
        window = _offer()
        original = _issue(window, launches)
        with tb.connect(original) as app:
            target = _snapshot(app)
            _run(app, target, "project.list", identifier="first")
            with pytest.raises(tb.WorkbenchError, match="LIMIT_EXCEEDED"):
                _issue(window, launches)
        second = _issue(window, launches)
        with tb.connect(second) as app:
            other = _snapshot(app)
            assert other.target_id != target.target_id
            with pytest.raises(tb.WorkbenchError, match="NOT_FOUND"):
                app.ops.tasks.status("first")
        with tb.connect(original) as app:
            assert _snapshot(app).target_id == target.target_id
            assert app.ops.tasks.status("first").id == "first"
        with tb.connect(second) as app:
            assert _snapshot(app).target_id == other.target_id

    run_script(qt, exercise)


def test_failed_probe_and_lost_unclaimed_reply_return_slots(desktop, monkeypatch):
    from transbridge.infra.workbench_ipc import availability
    from transbridge.sdk import _reservation

    qt, bridge, launches = desktop
    monkeypatch.setattr(workbench_bridge, "_MAX_AUTO_SESSIONS", 1)
    codex_launch.prepare_launch(None, uuid4().hex, None)
    bridge.enable_discovery()
    now = [0]
    monkeypatch.setattr(availability, "monotonic", lambda: now[0])

    def exercise():
        window = _offer()
        abandoned = _issue(window, launches)
        now[0] += 61
        probe = _issue(window, launches)
        assert _retired(abandoned)
        with tb.connect(probe) as app:
            _snapshot(app)
        _reservation.abandon(window["window_id"], probe)
        original = _issue(window, launches)
        assert _retired(probe)
        with tb.connect(original) as app:
            _run(app, _snapshot(app), "project.list", identifier="keep")
        _reservation.abandon(window["window_id"], original)
        now[0] += 60 * 60 * 48
        with tb.connect(original) as app:
            assert app.ops.tasks.status("keep").id == "keep"

    run_script(qt, exercise)


def test_choose_one_of_two_windows_by_unique_name_or_explicit_id(desktop, tmp_path):
    qt, bridge, launches = desktop
    codex_launch.prepare_launch(None, uuid4().hex, None)
    root = tmp_path / "other-projects"
    database = _sample_project(tmp_path, root)
    with _workbench(root, qt) as (host, coordinator, _):
        failures = _begin_open(host, coordinator, database)
        _wait_until(qt, lambda: host.project_open_worker is None)
        assert not failures
        other = WorkbenchBridge(host.context, host.workbench.preview, host.workbench)
        try:
            bridge.enable_discovery()
            other.enable_discovery()

            def choose():
                deadline = monotonic() + 6
                while True:
                    windows = _auto.probe(list_only=True, project=None, window_id=None)["windows"]
                    if len(windows) == 2 and not any(item["error"] for item in windows):
                        break
                    assert monotonic() < deadline
                    sleep(0.03)
                assert all("ticket" not in item and "launch_id" not in item for item in windows)
                assert _auto.probe(list_only=False, project=None, window_id=None)["error"] == "AMBIGUOUS_WINDOW"
                project = _auto.probe(list_only=False, project="Script test", window_id=None)
                launches.append(project["launch_id"])
                assert project["project_match"] and project["project_id"]
                empty = next(item for item in windows if not item["project_id"])
                blank = _auto.probe(list_only=False, project=None, window_id=empty["window_id"])
                launches.append(blank["launch_id"])
                assert blank["project_id"] is None and blank["window_id"] != project["window_id"]
                with tb.connect(blank["launch_id"]) as client:
                    new = _navigate(
                        client, _snapshot(client), "project.create", name="Script test", variant_name="Review copy"
                    )
                    assert new.project_id != project["project_id"]
                ambiguous = _auto.probe(list_only=False, project="Script test", window_id=None)
                assert ambiguous["error"] == "AMBIGUOUS_WINDOW" and len(ambiguous["windows"]) == 2
                review = _auto.probe(list_only=False, project="Script test", variant="Review copy")
                launches.append(review["launch_id"])
                assert review["project_id"] == new.project_id and review["variant_match"]
                assert review["window_id"] == blank["window_id"]
                by_file = _auto.probe(list_only=False, project="Script test", source=project["source"])
                launches.append(by_file["launch_id"])
                assert by_file["project_id"] == project["project_id"] and by_file["source_match"]
                with tb.connect(project["launch_id"]) as client:
                    assert _snapshot(client).project_id == project["project_id"]

            run_script(qt, choose, timeout=30)
        finally:
            other.close()


def test_switch_invalidates_old_ticket_and_close_expires_all_launches(desktop):
    from transbridge.sdk._rendezvous import discover

    qt, bridge, launches = desktop
    codex_launch.prepare_launch(None, uuid4().hex, None)
    bridge.enable_discovery()

    def switch():
        first = _issue(_offer(), launches)
        with tb.connect(first) as app:
            original = _navigate(app, _snapshot(app), "project.create", name="Tower")
            old = _offer()
            assert old["project_id"] == original.project_id
            second = _issue(old, launches)
            with tb.connect(second) as peer:
                previous = _snapshot(peer)
                current = _navigate(app, original, "project.create", name="Gate")
                with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                    _issue(old, launches)
                with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                    _run(peer, previous, "project.create_variant", name="Stale write")
                assert _snapshot(peer).project_id == current.project_id
                _navigate(app, current, "project.open", project_id=original.project_id)
                with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                    _issue(old, launches)
                fresh = _offer()
                assert fresh["window_id"] == old["window_id"] and fresh["project_id"] == original.project_id
                return fresh

    offer = run_script(qt, switch, timeout=30)
    bridge.close()
    _wait_until(qt, lambda: not _discovery.window_ids() and all(_retired(launch) for launch in launches))
    assert _retired(offer["window_id"])

    def closed():
        assert discover() == []
        with pytest.raises(tb.WorkbenchError, match="WINDOW_NOT_FOUND"):
            _issue(offer, launches)
        for launch in launches:
            with pytest.raises(tb.WorkbenchError, match="BINDING_EXPIRED"):
                tb.connect(launch)

    run_script(qt, closed)
