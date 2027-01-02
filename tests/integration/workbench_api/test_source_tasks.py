"""Exercise source preparation, registration and append on a real Qt workbench."""

from dataclasses import replace
import json
from threading import Event
from types import SimpleNamespace

import pytest

from tests.contracts.io.test_open_translation_file import FORMATS, source_file
from tests.integration.gui.test_project_paged_workbench import _application, _workbench
from tests.integration.workbench_api.test_workbench_scripts import Loopback, _connected_workbench, run_script
from tests.plugin_fixtures import write_plugin
from transbridge import sdk as tb
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.projects import ProjectProvisioningRequest
from transbridge.desktop_actions.paths import file_request
from transbridge.ui.coordinators.mod_tasks import ModTasks
from transbridge.ui.coordinators.workbench_bridge import WorkbenchBridge

pytestmark = pytest.mark.integration


@pytest.fixture
def empty_project(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    app = _application(monkeypatch)
    with _workbench(tmp_path / "data", app) as (host, _, _services):
        created = host.project_commands.create_project(ProjectProvisioningRequest("Import"), host.runtime_context)
        assert created.is_success, created.diagnostics
        ctx = host.context
        ctx.dictionary_base_dir = tmp_path / "dictionary"
        host.workbench.app_runtime = SimpleNamespace(tasks=None, use_cases=host.app_runtime.use_cases)
        ctx.mod_tasks = ModTasks(ctx, host.workbench)
        loopback = Loopback()
        bridge = WorkbenchBridge(ctx, host.workbench.preview, host.workbench, transport_factory=loopback)
        try:
            launch = bridge.start()

            def invoke(script):
                def connect():
                    with loopback.connect(launch) as client:
                        return script(client)

                return run_script(app, connect)

            yield ctx, invoke
        finally:
            bridge.close()
            ctx.mod_tasks.close()


def _start(client, action, path, *, identifier=None, **options):
    args = {"path": str(path), **options}
    task = client.ops.tasks.start(action, args, operation_id=identifier or tb.new_operation_id())
    done = task.wait()
    assert done.status == "completed", done
    return done.result


def test_registration_waits_for_temporary_window_activity_without_repeating_the_import(
    empty_project, tmp_path, monkeypatch
):
    from transbridge.ui.coordinators import workbench_connection

    ctx, invoke = empty_project
    ready = iter((False, False, True))
    monkeypatch.setattr(workbench_connection, "navigation_idle", lambda host: next(ready))
    plugin = write_plugin(tmp_path / "Unique.esp", [(0x800, "Guard", "Watchman")])
    receipt = invoke(lambda app: _start(app, "sources.register", plugin))
    assert receipt.activated and len(ctx.slots) == 1
    assert ctx.active_slot.source_id == receipt.source_id
    assert next(ready, None) is None


@pytest.mark.parametrize("kind", FORMATS)
def test_inspect_and_register_first_source_keeps_connection_and_snapshot(empty_project, tmp_path, kind):
    ctx, invoke = empty_project
    path = source_file(tmp_path, kind)
    original = path.read_bytes()

    def script(client):
        initial = client.context.snapshot()
        assert initial.source_id is None
        preview = _start(client, "sources.inspect", path)
        assert preview.format == kind and preview.entry_count == 1
        assert client.context.snapshot().source_id is None
        receipt = _start(client, "sources.register", path, identifier="first")
        assert receipt.activated and receipt.format == kind and receipt.source_id
        activated = client.context.snapshot()
        assert activated.source_id == receipt.source_id and activated.target_id != initial.target_id
        with client.data.entries.scan(scope="source") as rows:
            (row,) = rows
        state = client.context.snapshot()
        selected = client.ops.workbench.select([row.ref], expected_view=state.view_revision).wait()
        assert selected.selected_count == receipt.entry_count == 1
        return receipt

    receipt = invoke(script)
    assert invoke(lambda client: client.ops.tasks.status("first").result) == receipt
    assert len(ctx.project_sources) == 1
    snapshot = ctx.active_slot.source_snapshot
    assert snapshot.format_id == kind
    assert snapshot.require_namespace().value == ctx.active_slot.source_namespace
    if kind in {"binary.eet", "sst.ssu8", "sst.ssu9"}:
        assert snapshot.content == original
    elif kind == "plugin.sse":
        assert snapshot.content is None and ctx.active_slot.reference_path == str(path)
    assert path.read_bytes() == original
    assert not ctx.project_opening
    assert ctx.project_commands.save(ctx.runtime_context).is_success


@pytest.mark.parametrize("kind", (*FORMATS, "json.transbridge"))
def test_append_targets_only_active_source_and_preserves_manual_edits_by_default(empty_project, tmp_path, kind):
    ctx, invoke = empty_project
    donor = source_file(tmp_path, "xml.xt" if kind == "json.transbridge" else kind)
    path = tmp_path / "Test.esp"
    invoke(lambda client: _start(client, "sources.register", path))
    (row,) = ctx.collection
    if kind == "json.transbridge":
        donor = tmp_path / "donor.json"
        donor.write_text(json.dumps([{**row.to_dict(), "translation": "你好", "stage": 1}]), encoding="utf-8")
    assert ctx.project_commands.replace_entry_states({row.identity: ("Manual", 1)}, ctx.runtime_context).is_success

    def script(client):
        assert _start(client, "sources.append", donor).added_count == 0
        with client.data.entries.scan(scope="source") as rows:
            assert next(rows).translation == "Manual"
        changed = _start(client, "sources.append", donor, replace_existing=True)
        assert changed.added_count == changed.total_count == 1
        assert _start(client, "sources.append", donor, replace_existing=True).added_count == 0

    invoke(script)
    assert len(ctx.project_sources) == 1
    assert ctx.collection.get(row.identity).translation == "你好"


def test_invalid_files_and_duplicate_registration_leave_original_source_usable(empty_project, tmp_path):
    ctx, invoke = empty_project
    plugin = write_plugin(tmp_path / "Base.esp", [(0x800, "Name", "Hello")])
    ambiguous = tmp_path / "unknown.json"
    ambiguous.write_text("[]", encoding="utf-8")

    def script(client):
        for path in (plugin.name, tmp_path, ambiguous):
            with pytest.raises(tb.WorkbenchError):
                _start(client, "sources.register", path)
        receipt = _start(client, "sources.register", plugin)
        with pytest.raises(tb.WorkbenchError):
            _start(client, "sources.register", plugin)
        assert client.context.snapshot().source_id == receipt.source_id
        with client.data.entries.scan(scope="source") as rows:
            assert [row.original for row in rows] == ["Hello"]

    invoke(script)
    assert not ctx.project_opening and len(ctx.project_sources) == 1


def test_cancel_before_registration_commit_releases_view_and_keeps_launch(empty_project, tmp_path, monkeypatch):
    from transbridge.desktop_actions import source_import

    ctx, invoke = empty_project
    ready, proceed = Event(), Event()
    before_commit = source_import._commit_registration
    path = source_file(tmp_path, "xml.xt")

    def pause(target, opened, request, authority):
        ready.set()
        assert proceed.wait(5)
        return before_commit(target, opened, request, authority)

    monkeypatch.setattr(source_import, "_commit_registration", pause)

    def script(client):
        tasks = client.ops.tasks
        job = tasks.start("sources.register", {"path": str(path)}, operation_id="cancelled")
        try:
            assert ready.wait(5)
            tasks.cancel(job.id)
        finally:
            proceed.set()
        assert job.wait().status == "cancelled"
        assert client.context.snapshot().source_id is None

    invoke(script)
    assert not ctx.project_opening and not ctx.project_sources
    assert invoke(lambda client: _start(client, "sources.register", path)).activated


def test_plugin_without_translatable_rows_keeps_the_workbench_available(empty_project, tmp_path):
    ctx, invoke = empty_project
    path = write_plugin(tmp_path / "Empty.esp", [(0x800, "Blank", " ")])
    assert invoke(lambda client: _start(client, "sources.inspect", path)).entry_count == 0
    receipt = invoke(lambda client: _start(client, "sources.register", path))
    assert receipt.activated and receipt.entry_count == 0
    assert invoke(lambda client: client.context.snapshot()).source_id == receipt.source_id
    assert not ctx.project_opening


def test_paged_append_then_register_rejects_old_refs_and_reads_every_new_page(tmp_path, monkeypatch):
    with _connected_workbench(tmp_path, monkeypatch) as (app, host, _, bridge, loopback):
        ctx = host.context
        previous = ctx.active_slot
        distant = tuple(ctx.collection)[599]
        donor = tmp_path / "donor.json"
        donor.write_text(
            json.dumps([{"key": distant.key, "original": distant.original, "translation": "Imported"}]),
            encoding="utf-8",
        )
        new = write_plugin(tmp_path / "Added.esp", [(0x800 + i, f"Added{i:03}", f"New {i:03}") for i in range(300)])
        ctx.dictionary_base_dir = tmp_path / "dictionary"
        host.workbench.app_runtime = SimpleNamespace(tasks=None, use_cases=host.app_runtime.use_cases)
        ctx.mod_tasks = ModTasks(ctx, host.workbench)
        try:
            launch = bridge.start()

            def invoke():
                with loopback.connect(launch) as client:
                    assert _start(client, "sources.append", donor).added_count == 1
                    with client.data.entries.scan(scope="source") as rows:
                        last = list(rows)[-1]
                    assert last.translation == "Imported"
                    assert _start(client, "sources.register", new).activated
                    with pytest.raises(tb.WorkbenchError, match="SCOPE_DENIED"):
                        client.data.entries.read([last.ref])
                    with client.data.entries.scan(scope="source", page_size=33) as rows:
                        assert [row.original for row in rows] == [f"New {i:03}" for i in range(300)]

            run_script(app, invoke)
            assert previous.collection.get(distant.identity).translation == "Imported"
            assert len(ctx.project_sources) == 3
            assert all(not row.translation for row in ctx.collection)
        finally:
            bridge.close()
            ctx.mod_tasks.close()


def test_file_action_cannot_expand_an_existing_path_grant(tmp_path):
    from transbridge.application.contracts import RequestContext

    root = tmp_path / "authorized"
    root.mkdir()
    caller = RequestContext("workbench")
    narrowed = file_request(caller, root)
    assert narrowed == replace(caller, authorized_roots=(str(root),))
    assert caller.authorized_roots == ()
    with pytest.raises(TaskError) as error:
        file_request(narrowed, tmp_path)
    assert error.value.code == "PATH_OUTSIDE_GRANT"
