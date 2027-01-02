# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Keep a window connection while retiring all authority over a previous project or variant."""

import os
import socket
from threading import Event
from time import monotonic, sleep

import pytest

from tests.integration.workbench_api.test_codex_workflow import _offline_provider, desktop as desktop_fixture
from tests.integration.workbench_api.test_workbench_scripts import run_script
from transbridge import sdk as tb
from transbridge.application.mod_tasks.types import TaskError
from transbridge.desktop_actions import catalog
from transbridge.ui.coordinators import codex_launch, codex_workspace

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows desktop entry point")]
desktop = desktop_fixture


@pytest.fixture(autouse=True)
def isolated_window(tmp_path, monkeypatch):
    # The desktop fixture supplies an empty credential store, temporary settings and a loopback transport.
    monkeypatch.setattr(codex_launch, "documents_directory", lambda: tmp_path / "Documents")
    monkeypatch.setattr(codex_workspace, "location_directory", lambda: tmp_path / "local")
    attempts = []

    def offline(*_args, **_kwargs):
        attempts.append(True)
        raise AssertionError("This workbench journey must be entirely local")

    monkeypatch.setattr(socket, "getaddrinfo", offline)
    monkeypatch.setattr(socket.socket, "connect", offline)
    yield
    assert not attempts


def _action(client, state, action, **params):
    task = client.ops.tasks.start(action, params, operation_id=tb.new_operation_id(), expected_target=state.target_id)
    record = task.wait(timeout=10)
    assert record.status == "completed", record
    return record


def _ready(client):
    deadline = monotonic() + 5
    while True:
        try:
            state = client.context.snapshot()
        except tb.WorkbenchError as error:
            # The first filter completion after installation may race a snapshot's view check.
            if error.code != "VIEW_CHANGED" or monotonic() >= deadline:
                raise
        else:
            if state.ready or state.source_key is None:
                assert state.target_id
                return state
            if monotonic() >= deadline:
                pytest.fail("The newly installed workbench did not finish loading")
        sleep(0.01)


def _dialogue(client):
    with client.data.entries.scan(scope="source", fields=("identity", "original", "translation")) as rows:
        return next(row for row in rows if row.original.startswith("Open"))


def _edit(client, state, text):
    dialogue = _dialogue(client)
    client.ops.workbench.select([dialogue.ref], expected_view=state.view_revision).wait()
    capture = client.context.capture_selection(for_edit=True)
    (row,) = capture.entries()
    assert row.original == dialogue.original
    change = tb.TranslationEdit(row.ref, translation=text)
    operation = client.ops.translation.apply(capture, [change], operation_id=tb.new_operation_id())
    assert operation.count == 1 and operation.status == "staged"
    return operation.id


def _reject_old_evidence(client, previous, capture, ref, edit_id, task_id):
    with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
        _action(client, previous, "labels.create", name="Stale write")
    with pytest.raises(tb.WorkbenchError, match="TASK_NOT_FOUND"):
        client.ops.tasks.status(task_id)
    with pytest.raises(tb.WorkbenchError, match="OPERATION_NOT_FOUND"):
        client.ops.history.undo(edit_id)
    with pytest.raises(tb.WorkbenchError, match="SCOPE_DENIED"):
        client.data.entries.read([ref])
    with pytest.raises(tb.WorkbenchError, match="SCOPE_DENIED"):
        list(capture.entries())
    with pytest.raises(tb.WorkbenchError, match="READ_REQUIRED|SCOPE_DENIED"):
        change = tb.TranslationEdit(ref, translation="Stale edit")
        client.ops.translation.apply(capture, [change], operation_id=tb.new_operation_id())


def test_copied_variant_rejects_old_edits_undo_and_delayed_publish_even_after_return(desktop, monkeypatch):
    qt, window, transport = desktop
    launch = transport.launch_id
    # Hold a real detached publisher past the switch, as a late model response would do.
    spec, read = catalog.handlers()["project.state"]
    publishers = []

    def remember_publisher(run, action, params):
        publishers.append(run.execution(detached=True))
        return read(run, action, params)

    monkeypatch.setitem(catalog.handlers(), "project.state", (spec, remember_publisher))

    def script():
        with transport.connect(launch) as client:
            original = _ready(client)
            edit_id = _edit(client, original, "Original version")
            dirty = _ready(client)
            assert dirty.dirty
            args = {"name": "Second version", "copy_active": True}
            with pytest.raises(tb.WorkbenchError, match="DIRTY_PROJECT"):
                _action(client, dirty, "project.create_variant", **args)
            before = _ready(client)
            assert before.target_id == dirty.target_id and before.dirty
            assert client.ops.history.status(edit_id).status == "staged"
            receipt = _action(client, before, "project.state")
            capture = client.context.capture_selection(for_edit=True)
            (row,) = capture.entries()
            assert row.translation == "Original version"
            with client.data.entries.scan(scope="source", fields=("identity",), page_size=1) as scan:
                next(scan)
                previous = _dialogue(client)
                _action(client, before, "project.create_variant", save_current=True, **args)
                copied = _ready(client)
                assert copied.project_id == original.project_id and copied.variant_id != original.variant_id
                assert copied.source_id == original.source_id and copied.target_id != before.target_id
                duplicate = _dialogue(client)
                assert duplicate.identity == previous.identity and duplicate.translation == previous.translation
                with pytest.raises(tb.WorkbenchError, match="CURSOR_EXPIRED"):
                    next(scan)
            _reject_old_evidence(client, before, capture, row.ref, edit_id, receipt.id)
            second_edit = _edit(client, _ready(client), "Independent edit")
            with pytest.raises(tb.WorkbenchError, match="DIRTY_PROJECT"):
                _action(client, copied, "project.switch_variant", variant_id=original.variant_id)
            assert _dialogue(client).translation == "Independent edit"
            _action(client, copied, "project.switch_variant", variant_id=original.variant_id, save_current=True)
            restored = _ready(client)
            assert restored.variant_id == original.variant_id and restored.target_id not in {
                before.target_id,
                copied.target_id,
            }
            _reject_old_evidence(client, before, capture, row.ref, edit_id, receipt.id)
            with pytest.raises(tb.WorkbenchError, match="OPERATION_NOT_FOUND"):
                client.ops.history.undo(second_edit)
            with pytest.raises(TaskError) as error:
                publishers[0].safe_mutate_wait(lambda: pytest.fail("Retired publisher entered the UI"))
            assert error.value.code in {"SOURCE_CHANGED", "CANCELLED"}
            assert _dialogue(client).translation == "Original version" and not restored.dirty

        with transport.connect(launch) as client:
            current = _ready(client)
            assert current.target_id == restored.target_id
            _action(client, current, "project.switch_variant", variant_id=copied.variant_id)
            assert _ready(client).variant_id == copied.variant_id
            assert _dialogue(client).translation == "Independent edit"

    run_script(qt, script, timeout=30)
    assert window.workbench_bridge.active and transport.launch_id == launch
    assert window.context.active_variant == "Second version"
    assert window.tool_windows.assistant_panel is None


def _translate_dialogue(client, state):
    job = _action(client, state, "translation.start", refs=[_dialogue(client).ref]).result
    deadline = monotonic() + 10
    while monotonic() < deadline:
        status = _action(client, state, "translation.status", task_id=job.task_id).result
        if status.is_terminal:
            assert status.status == "completed" and status.result.merge.applied_count == 1
            return job
        sleep(0.05)
    pytest.fail("Offline translation did not finish")


def _reject_old_result(client, state, job):
    assert _action(client, state, "translation.history").result.total == 0
    with pytest.raises(tb.WorkbenchError, match="TASK_RESULT_UNAVAILABLE"):
        _action(client, state, "translation.results", result_id=job.result_id)
    with pytest.raises(tb.WorkbenchError, match="TASK_RESULT_MERGE_FAILED"):
        _action(client, state, "translation.merge", result_id=job.result_id)


def test_switch_projects_saves_only_on_request_and_does_not_resurrect_translation_jobs(desktop, monkeypatch, tmp_path):
    qt, window, transport = desktop
    launch = transport.launch_id
    calls = _offline_provider(monkeypatch)

    def script():
        with transport.connect(launch) as client:
            first = _ready(client)
            files = [f"Plugin{index}.esp" for index in range(52)]
            preview = _action(client, first, "archive.filter", files=files)
            page = {"task_id": preview.id, "category": "kept", "offset": 50}
            assert _action(client, first, "archive.page", **page).result.rows == tuple(files[50:])
            job = _translate_dialogue(client, first)
            translated = _dialogue(client)
            assert translated.translation and _ready(client).dirty
            assert _action(client, first, "translation.results", result_id=job.result_id).result.total == 1
            with pytest.raises(tb.WorkbenchError, match="DIRTY_PROJECT"):
                _action(client, first, "project.create", name="Other project")
            assert _ready(client).target_id == first.target_id
            _action(client, first, "project.create", name="Other project", save_current=True)
            second = _ready(client)
            assert second.project_id != first.project_id and second.source_id is None
            assert second.target_id != first.target_id
            with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                _action(client, first, "project.open", project_id=first.project_id)
            assert _ready(client).project_id == second.project_id

        with transport.connect(launch) as client:
            current = _ready(client)
            assert current.target_id == second.target_id
            with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                client.ops.tasks.start("labels.create", {"name": "Unscoped"}, operation_id=tb.new_operation_id())
            source = "Tower.xml" if "window" in translated.original else "Gate.xml"
            _action(client, current, "sources.register", path=str(tmp_path / source))
            populated = _ready(client)
            assert populated.dirty and populated.project_id == second.project_id
            duplicate = _dialogue(client)
            assert duplicate.original == translated.original and not duplicate.translation
            _reject_old_result(client, populated, job)
            with pytest.raises(tb.WorkbenchError, match="TASK_NOT_FOUND"):
                _action(client, populated, "archive.page", **page)
            with pytest.raises(tb.WorkbenchError, match="DIRTY_PROJECT"):
                _action(client, populated, "project.open", project_id=first.project_id)
            assert _ready(client).target_id == populated.target_id and not _dialogue(client).translation
            _action(client, populated, "project.open", project_id=first.project_id, save_current=True)
            reopened = _ready(client)
            assert reopened.project_id == first.project_id and reopened.variant_id == first.variant_id
            assert reopened.target_id not in {first.target_id, second.target_id}
            assert not reopened.dirty
            _reject_old_result(client, reopened, job)
            with pytest.raises(tb.WorkbenchError, match="TASK_NOT_FOUND"):
                _action(client, reopened, "archive.page", **page)
            with pytest.raises(tb.WorkbenchError, match="TASK_NOT_FOUND"):
                _action(client, reopened, "translation.status", task_id=job.task_id)
            with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                _action(client, first, "labels.create", name="Stale label")
            after = _dialogue(client)
            assert after.identity == translated.identity and after.translation == translated.translation
            assert not _action(client, reopened, "labels.list").result.labels

    run_script(qt, script, timeout=30)
    assert calls and window.workbench_bridge.active and transport.launch_id == launch
    assert window.context.project_name == "Two files" and not window.context.dirty
    assert window.tool_windows.assistant_panel is None


def test_failed_explicit_save_leaves_the_original_visit_and_changes_intact(desktop, monkeypatch):
    qt, window, transport = desktop

    def fail_save(*, on_finished):
        on_finished(False)
        return True

    monkeypatch.setattr(window, "save_current_project_async", fail_save)

    def script():
        with transport.connect(transport.launch_id) as client:
            original = _ready(client)
            _edit(client, original, "Still unsaved")
            with pytest.raises(tb.WorkbenchError, match="SAVE_FAILED"):
                _action(client, original, "project.create", name="Never created", save_current=True)
            current = _ready(client)
            assert current.target_id == original.target_id and current.dirty
            assert _dialogue(client).translation == "Still unsaved"
            assert _action(client, current, "project.list").result.total == 1

    run_script(qt, script)


def test_accepted_writes_and_navigation_queued_behind_a_switch_cannot_follow_it(desktop, monkeypatch):
    qt, window, transport = desktop
    ready, release = Event(), Event()
    spec, create = catalog.handlers()["project.create_variant"]

    def wait_for_queue(run, action, params):
        ready.set()
        assert release.wait(5)
        return create(run, action, params)

    monkeypatch.setitem(catalog.handlers(), "project.create_variant", (spec, wait_for_queue))

    def script():
        with transport.connect(transport.launch_id) as client:
            original = _ready(client)

            def submit(action, name):
                return client.ops.tasks.start(
                    action, {"name": name}, operation_id=tb.new_operation_id(), expected_target=original.target_id
                )

            change = submit("project.create_variant", "Final version")
            try:
                assert ready.wait(5)
                write = submit("labels.create", "Old target only")
                navigate = submit("project.create", "Do not create")
                assert write.status == navigate.status == "running"
            finally:
                release.set()
            assert change.wait(timeout=10).status == "completed"
            current = _ready(client)
            assert current.variant_id != original.variant_id and current.project_id == original.project_id
            with pytest.raises(tb.WorkbenchError, match="TASK_NOT_FOUND"):
                write.wait(timeout=10)
            with pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
                navigate.wait(timeout=10)
            assert _action(client, current, "project.list").result.total == 1
            assert not _action(client, current, "labels.list").result.labels

    run_script(qt, script)
    assert window.context.active_variant == "Final version" and not window.context.dirty
