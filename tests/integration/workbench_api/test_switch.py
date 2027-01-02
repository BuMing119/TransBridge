# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exercise source changes, stale input and background guards on a live paged project."""

from threading import Event
from time import monotonic, sleep

import pytest

from tests.integration.workbench_api.desktop import desktop
from tests.integration.workbench_api.test_workbench_scripts import run_script
from transbridge import sdk as tb
from transbridge.application.mod_tasks.types import TaskError
from transbridge.desktop_actions import catalog

pytestmark = pytest.mark.integration


def _switch(client, key, identifier=None):
    task = client.ops.tasks.start("project.switch", {"key": key}, operation_id=identifier or tb.new_operation_id())
    done = task.wait()
    assert done.status == "completed" and done.result.key == key
    deadline = monotonic() + 5
    while not (state := client.context.snapshot()).ready and monotonic() < deadline:
        sleep(0.01)
    assert state.ready
    return state


def test_switch_invalidates_old_handles_and_late_merges_even_on_round_trip(tmp_path, monkeypatch):
    with desktop(tmp_path, monkeypatch) as (qt, host, table, bridge, loopback):
        first, second = host.context.slots
        table.selectRow(1)
        launch = bridge.start()
        spec, state = catalog.handlers()["project.state"]
        late = []

        def capture(run, action, params):
            late.append(run.execution(detached=True))
            return state(run, action, params)

        monkeypatch.setitem(catalog.handlers(), "project.state", (spec, capture))

        def script():
            with loopback.connect(launch) as client:
                tasks = client.ops.tasks
                assert "fomod.review" in tasks.actions() and "project.switch" in tasks.actions()
                tasks.start("project.state", {}, operation_id="state").wait()
                initial = client.context.snapshot()
                selection = client.context.capture_selection(at="launch", for_edit=True)
                (row,) = selection.entries()
                edit = [tb.TranslationEdit(row.ref, translation="Old source only")]
                with client.data.entries.scan(scope="source", fields=("identity",), page_size=1) as scan:
                    original = next(scan)
                    assert original.ref != row.ref and original.identity
                    with pytest.raises(tb.WorkbenchError, match="SOURCE_NOT_FOUND"):
                        _switch(client, "unknown")
                    assert client.context.snapshot().source_key == first
                    other = _switch(client, second, "to-other")
                    assert initial.target_id != other.target_id
                    with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                        tasks.start(
                            "dictionary.apply",
                            {"scope": "source"},
                            operation_id="old",
                            expected_target=initial.target_id,
                        )
                    assert other.source_key == second and other.count == 300 and other.selected_count == 0
                    assert client.context.capture_selection(at="launch").count == 0
                    with pytest.raises(tb.WorkbenchError, match="CURSOR_EXPIRED"):
                        next(scan)
                with pytest.raises(tb.WorkbenchError, match="SCOPE_DENIED"):
                    tasks.start("project.statistics", {"refs": [row.ref]}, operation_id="stale")
                with pytest.raises(tb.WorkbenchError, match="READ_REQUIRED"):
                    client.ops.translation.apply(selection, edit, operation_id="late-edit")
                with client.data.entries.scan(scope="source") as rows:
                    assert next(rows).original.startswith("Other ")
                restored = _switch(client, first)
                assert restored.count == 600 and restored.target_id not in {initial.target_id, other.target_id}
                with pytest.raises(TaskError) as error:
                    late[0].safe_mutate_wait(lambda: pytest.fail("A late write reached the original file"))
                assert error.value.code == "SOURCE_CHANGED"
                with pytest.raises(tb.WorkbenchError, match="SCOPE_DENIED"):
                    list(selection.entries())
                # Identical ID after a reconnect or a changed view means receipt lookup only.
                replay = tasks.start("project.switch", {"key": second}, operation_id="to-other").wait()
                assert replay.result.key == second and client.context.snapshot().source_key == first
            with loopback.connect(launch) as client:
                assert client.context.snapshot().source_key == first
                assert _switch(client, second).source_key == second

        run_script(qt, script)
        assert bridge.active and not host.context.dirty
        host.context.activate_slot(first)
        assert bridge.active and loopback.started

        def check_manual_change():
            with loopback.connect(launch) as client:
                tasks = client.ops.tasks
                with pytest.raises(tb.WorkbenchError, match="TASK_NOT_FOUND"):
                    tasks.status("state")
                with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                    tasks.start("labels.create", {"name": "stale"}, operation_id="late-label")
                current = client.context.snapshot()
                assert current.source_key == first
                files = tasks.start("project.files", {}, operation_id="files", expected_target=current.target_id)
                assert len(files.wait().result.files) == 2

        run_script(qt, check_manual_change)


def test_target_change_during_receipt_delivery_requires_a_successful_new_snapshot(tmp_path, monkeypatch):
    from transbridge.application.workbench_api import session

    with desktop(tmp_path, monkeypatch) as (qt, host, _, bridge, loopback):
        first, second = host.context.slots
        launch = bridge.start()
        dispatch = host.context.mod_tasks.dispatch
        encode = session.encode_response
        switched = Event()
        rejected = Event()

        def delayed_response(request_id, result=None, *, error=None):
            payload = encode(request_id, result, error=error)
            if result and result.get("id") == "before" and result["status"] == "completed":
                dispatch.call(lambda: host.context.activate_slot(second), lambda: None)
                switched.set()
            elif switched.is_set() and result and "target_id" in result and not rejected.is_set():
                rejected.set()
                raise tb.WorkbenchError("FRAME_TOO_LARGE")
            return payload

        monkeypatch.setattr(session, "encode_response", delayed_response)

        def script():
            with loopback.connect(launch) as client:
                before = client.context.snapshot()
                assert before.source_key == first
                with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                    client.ops.tasks.start("project.state", {}, operation_id="before").wait()
                with pytest.raises(tb.WorkbenchError, match="FRAME_TOO_LARGE"):
                    client.context.snapshot()
                with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                    client.context.capture_selection(for_edit=True)
                current = client.context.snapshot()
                assert current.source_key == second and current.target_id != before.target_id

        run_script(qt, script)
        assert bridge.active and rejected.is_set()


def test_write_queued_behind_switch_cannot_retarget_to_the_new_source(tmp_path, monkeypatch):
    with desktop(tmp_path, monkeypatch) as (qt, host, _, bridge, loopback):
        first, second = host.context.slots
        launch = bridge.start()
        spec, switch = catalog.handlers()["project.switch"]
        pending, release = Event(), Event()

        def wait_until_queued(run, action, params):
            pending.set()
            assert release.wait(5)
            return switch(run, action, params)

        monkeypatch.setitem(catalog.handlers(), "project.switch", (spec, wait_until_queued))

        def script():
            with loopback.connect(launch) as client:
                tasks = client.ops.tasks
                change = tasks.start("project.switch", {"key": second}, operation_id="switch")
                try:
                    assert pending.wait(5)
                    assert client.context.snapshot().source_key == first
                    stale = tasks.start("labels.create", {"name": "Old file"}, operation_id="write")
                finally:
                    release.set()
                assert change.wait().result.key == second
                with pytest.raises(tb.WorkbenchError, match="SOURCE_CHANGED"):
                    stale.wait()
                assert not tasks.start("labels.list", {}, operation_id="check").wait().result.labels

        run_script(qt, script)
        assert host.context.active_key == second and not host.context.dirty


def test_edits_after_switch_use_fresh_evidence_and_preserve_old_file(tmp_path, monkeypatch):
    with desktop(tmp_path, monkeypatch) as (qt, host, table, bridge, loopback):
        first, second = host.context.slots
        table.selectRow(0)
        launch = bridge.start()

        def script():
            with loopback.connect(launch) as client:
                for key in (first, second):
                    state = _switch(client, key)
                    with client.data.entries.scan(scope="source") as rows:
                        ref = next(rows).ref
                    client.ops.workbench.select([ref], expected_view=state.view_revision).wait()
                    scope = client.context.capture_selection(for_edit=True)
                    (row,) = scope.entries()
                    assert not row.translation
                    edit = [tb.TranslationEdit(row.ref, translation=f"Edited {key}")]
                    assert client.ops.translation.apply(scope, edit, operation_id=tb.new_operation_id()).count == 1
                assert _switch(client, first).source_key == first
                with client.data.entries.scan(scope="source") as rows:
                    assert next(rows).translation == f"Edited {first}"

        run_script(qt, script)
        assert host.context.dirty
        assert table.entry_at_row(0).translation == f"Edited {first}"
