# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Navigate projects and translation variants from an empty main window without relaunching Codex."""

from functools import partial
import os
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import pytest

from tests.integration.gui.test_project_paged_workbench import _application, _wait_until
from tests.integration.workbench_api.test_desktop_connection import _require_logon_credentials, _retired
from tests.integration.workbench_api.test_workbench_scripts import Loopback, run_script
from tests.plugin_fixtures import write_plugin
from transbridge import sdk as tb
from transbridge.application.contracts import RequestContext
from transbridge.bootstrap import build_runtime
from transbridge.config.llm import LLMConfig
from transbridge.config.paratranz import ParatranzConfig
from transbridge.config.paratranz_credentials import UnavailableCredentialStore
from transbridge.infra.workbench_ipc.discovery import revoke
from transbridge.sdk import _discovery
from transbridge.ui.app import create_workbench_context
from transbridge.ui.coordinators import codex_launch, codex_workspace, workbench_bridge
from transbridge.ui.main_window import MainWindow

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows desktop connection")]


@pytest.fixture
def desktop(tmp_path, monkeypatch, request):
    pipe = getattr(request, "param", None) == "pipe"
    if pipe:
        _require_logon_credentials()
        monkeypatch.setattr(_discovery, "_local_data", lambda: tmp_path / "local")
        connect = tb.connect
    else:
        transport = Loopback()
        connect = transport.connect
        factory = partial(workbench_bridge.WorkbenchBridge, transport_factory=transport)
        monkeypatch.setattr(workbench_bridge, "WorkbenchBridge", factory)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr("transbridge.config.paths.default_data_path", lambda: tmp_path / "settings")
    monkeypatch.setattr("transbridge.ui.shell.window_lifecycle.WindowLifecycle.restore_state", lambda _: None)
    monkeypatch.setattr("transbridge.ui.coordinators.project_coordinator.workspace_path", lambda: tmp_path / "ws.json")
    monkeypatch.setattr(codex_launch, "documents_directory", lambda: tmp_path / "Documents")
    monkeypatch.setattr(codex_workspace, "location_directory", lambda: tmp_path / "locations")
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
    launch = None
    try:
        _wait_until(qt, lambda: window.project_open_worker is None)
        assert not window.context.active_project_id and window.tool_windows.assistant_panel is None
        launch = bridge.start()
        _wait_until(qt, lambda: bridge.status == "等待连接" or not bridge.active)
        assert bridge.active
        handoff = codex_launch.prepare_launch(None, launch, None)
        assert f"--launch {launch}" in handoff.command
        yield qt, window, partial(connect, launch), handoff.directory
        assert bridge.active and window.tool_windows.assistant_panel is None
    finally:
        bridge.disconnect()
        _wait_until(qt, lambda: window.project_open_worker is None and window.save_worker is None)
        window.tool_windows.dispose(wait_for_worker=True)
        window.context.close_projection()
        window.status_presenter.close()
        window._window_lifecycle._close_ready = True
        window.close()
        window.deleteLater()
        runtime.close()
        qt.processEvents()
        if pipe and launch:
            try:
                _wait_until(qt, lambda: _retired(launch))
            except AssertionError:
                revoke(launch)
                raise


def _run(app, state, action, *, identifier=None, **params):
    task = app.ops.tasks.start(
        action, params, operation_id=identifier or tb.new_operation_id(), expected_target=state.target_id
    )
    done = task.wait(timeout=10)
    assert done.status == "completed", done
    return done.result


def _snapshot(app, *, wait_for_rows=False):
    # Page installation can finish during a read. Never retry a write with a different target or view.
    deadline = monotonic() + 5
    while True:
        try:
            state = app.context.snapshot()
        except tb.WorkbenchError as error:
            if error.code != "VIEW_CHANGED" or monotonic() >= deadline:
                raise
        else:
            if not wait_for_rows or state.ready:
                return state
            assert monotonic() < deadline, state
        sleep(0.01)


def _navigate(app, state, action, **params):
    receipt = _run(app, state, action, **params)
    current = _snapshot(app)
    assert current.target_id and current.target_id != state.target_id
    assert current.project_id == receipt.project_id and current.variant_id == receipt.variant_id
    assert current.knowledge_dir == receipt.knowledge_dir
    return current


@pytest.mark.parametrize("desktop", ["pipe", "loopback"], indirect=True)
def test_one_launch_navigates_from_empty_window_across_projects_and_variants(desktop):
    qt, window, connect, workspace = desktop

    def script():
        with connect() as app:
            empty = _snapshot(app)
            assert empty.target_id and empty.project_id is empty.variant_id is empty.knowledge_dir is None
            assert _run(app, empty, "project.list").projects == ()
            assert _run(app, empty, "project.state").project_id is None
            with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                app.ops.tasks.start("project.create", {"name": "Unpinned"}, operation_id="unpinned").wait()
            with pytest.raises(tb.WorkbenchError, match="PROJECT_NOT_FOUND"):
                _run(app, empty, "project.open", project_id=uuid4().hex)
            empty = _snapshot(app)
            assert empty.project_id is None

            create = {"name": "Tower", "variant_name": "初稿", "identifier": "create-tower"}
            tower = _navigate(app, empty, "project.create", **create)
            assert tower.project_id and tower.variant_id and tower.source_id is None
            with pytest.raises(tb.WorkbenchError, match="SOURCE_REQUIRED"):
                with app.data.entries.scan(scope="source") as rows:
                    list(rows)
            assert Path(tower.knowledge_dir).parts[0] == "knowledge"
            note = workspace / tower.knowledge_dir / "note.md"
            note.write_text("Tower only", encoding="utf-8")
            receipt = app.ops.tasks.status("create-tower").result
            assert _run(app, empty, "project.create", **create) == receipt
            assert _snapshot(app).target_id == tower.target_id
            (initial,) = _run(app, tower, "project.variants", identifier="first-list").variants
            assert initial.is_active and initial.name == "初稿" and initial.variant_id == tower.variant_id
            review = _navigate(app, tower, "project.create_variant", name="审校")
            assert review.project_id == tower.project_id and review.variant_id != tower.variant_id
            assert review.knowledge_dir == tower.knowledge_dir
            variants = _run(app, review, "project.variants").variants
            assert {(v.name, v.is_active) for v in variants} == {("初稿", False), ("审校", True)}
            with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED|TASK_NOT_FOUND"):
                app.ops.tasks.status("create-tower")
            with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED|TASK_NOT_FOUND"):
                app.ops.tasks.status("first-list")
            with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED|TASK_NOT_FOUND"):
                _run(app, empty, "project.create", **create)

            with pytest.raises(tb.WorkbenchError, match="VARIANT_NOT_FOUND"):
                _run(app, review, "project.switch_variant", variant_id=uuid4().hex)
            current = _snapshot(app)
            assert current.variant_id == review.variant_id
            draft = _navigate(app, current, "project.switch_variant", variant_id=initial.variant_id)
            assert draft.variant_id == tower.variant_id and draft.target_id != tower.target_id
            with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                _run(app, tower, "project.create", name="Stale write")
            other = _navigate(app, draft, "project.create", name="Gate")
            assert other.project_id != tower.project_id and other.knowledge_dir != tower.knowledge_dir
            other_dir = workspace / other.knowledge_dir
            assert other_dir.is_dir() and not (other_dir / note.name).exists()
            projects = _run(app, other, "project.list").projects
            assert {(p.name, p.is_active) for p in projects} == {("Tower", False), ("Gate", True)}
            (prior,) = [p for p in projects if not p.is_active]
            restored = _navigate(app, other, "project.open", project_id=prior.project_id, identifier="restore")
            assert restored.project_id == tower.project_id and restored.variant_id == initial.variant_id
            assert restored.knowledge_dir == tower.knowledge_dir and note.read_text(encoding="utf-8") == "Tower only"
        with connect() as app:
            current = _snapshot(app)
            assert current.target_id == restored.target_id
            assert app.ops.tasks.status("restore").result.project_id == tower.project_id
            _run(app, other, "project.open", project_id=prior.project_id, identifier="restore")
            assert _snapshot(app).target_id == current.target_id
            assert _run(app, current, "project.state").variant_id == initial.variant_id
            return _navigate(app, current, "project.switch_variant", variant_id=review.variant_id)

    final = run_script(qt, script, timeout=30)
    assert window.context.active_project_id == final.project_id
    assert window.context.active_variant_id == final.variant_id


def test_manual_window_navigation_keeps_the_same_script_but_rejects_stale_requests(desktop):
    qt, window, connect, _ = desktop
    dispatch = window.context.mod_tasks.dispatch
    catalog = window.context.project_catalog

    def script():
        with connect() as app:
            original = _navigate(app, _snapshot(app), "project.create", name="Original")
            _navigate(app, original, "project.create_variant", name="Copy")
            other = _navigate(app, _snapshot(app), "project.create", name="Other")
            project = next(item for item in catalog.list_projects().projects if item.project_id == original.project_id)
            dispatch.call(lambda: window.project_coordinator.open_project_path(project.path), lambda: None)
            _wait_for_open()
            with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                _run(app, other, "project.create_variant", name="Wrong target")
            current = _snapshot(app)
            assert current.project_id == original.project_id and current.variant_id != original.variant_id
            dispatch.call(lambda: window.variant_coordinator.switch_variant(original.variant_id), lambda: None)
            _wait_for_open()
            with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                _run(app, original, "project.create", name="Old authorization")
            restored = _snapshot(app)
            assert restored.variant_id == original.variant_id and restored.target_id != original.target_id
            assert _run(app, restored, "project.variants").total == 2
            assert _run(app, restored, "project.list").total == 2

    def _wait_for_open():
        deadline = monotonic() + 10
        while dispatch.call(lambda: window.project_open_worker is not None, lambda: None):
            assert monotonic() < deadline
            sleep(0.01)

    run_script(qt, script, timeout=30)


def test_dirty_project_requires_explicit_save_and_old_edits_cannot_follow_the_variant(desktop, tmp_path):
    qt, window, connect, _ = desktop
    plugin = write_plugin(tmp_path / "A.esp", [(0x800, "Guard", "Watchman")])

    def script():
        with connect() as app:
            project = _navigate(app, _snapshot(app), "project.create", name="Guard")
            _run(app, project, "sources.register", path=str(plugin))
            active = _snapshot(app, wait_for_rows=True)
            with app.data.entries.scan(scope="source") as rows:
                (entry,) = rows
            app.ops.workbench.select([entry.ref], expected_view=active.view_revision).wait()
            scope = app.context.capture_selection(for_edit=True)
            (selected,) = scope.entries()
            edits = [tb.TranslationEdit(selected.ref, translation="守望者")]
            assert app.ops.translation.apply(scope, edits, operation_id="edit").status == "staged"
            dirty = _snapshot(app, wait_for_rows=True)
            assert dirty.dirty
            with pytest.raises(tb.WorkbenchError, match="DIRTY_PROJECT"):
                _run(app, dirty, "project.create_variant", name="Copied", copy_active=True)
            current = _snapshot(app)
            assert current.dirty and current.variant_id == project.variant_id
            assert _run(app, current, "project.variants").total == 1
            copied = _navigate(
                app, current, "project.create_variant", name="Copied", copy_active=True, save_current=True
            )
            assert copied.variant_id != project.variant_id and not copied.dirty
            assert _snapshot(app, wait_for_rows=True).selected_count == 0
            with pytest.raises(tb.WorkbenchError, match="OPERATION_NOT_FOUND"):
                app.ops.history.undo("edit", operation_id="stale-undo")
            with pytest.raises(tb.WorkbenchError, match="READ_REQUIRED|SCOPE_DENIED"):
                app.ops.translation.apply(scope, edits, operation_id="stale-edit")
            with app.data.entries.scan(scope="source") as rows:
                (copied_entry,) = rows
            assert copied_entry.translation == "守望者"
            restored = _navigate(app, copied, "project.switch_variant", variant_id=project.variant_id)
            assert not restored.dirty and _snapshot(app, wait_for_rows=True).variant_id == project.variant_id
            with pytest.raises(tb.WorkbenchError, match="OPERATION_NOT_FOUND"):
                app.ops.history.status("edit")
            with app.data.entries.scan(scope="source") as rows:
                (saved,) = rows
            assert saved.translation == copied_entry.translation

    run_script(qt, script, timeout=30)
    assert not window.context.dirty
