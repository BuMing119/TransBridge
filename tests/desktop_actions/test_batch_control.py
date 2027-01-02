# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Control translation and explicitly included sync jobs from one workbench launch."""

from dataclasses import replace
from types import SimpleNamespace

from jsonschema import Draft202012Validator
import pytest

from transbridge.application.contracts import RequestContext
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.tasks import JobSpec, JobState, OwnerRef, TaskRuntime
from transbridge.bootstrap.adapters import SystemClock, UuidGenerator
from transbridge.desktop_actions import translation
from transbridge.desktop_actions.execution.task_manager import TaskManager
from transbridge.desktop_actions.execution.task_runtime_bridge import task_metadata
from transbridge.desktop_actions.execution.types import ExecutionContext

_CALLER = RequestContext("workbench", project_id="p", variant_id="v", session_id="window")
_SCHEMA = Draft202012Validator(translation.ACTIONS["translation.control"].schema())


@pytest.fixture
def manager():
    TaskManager.reset()
    yield TaskManager()
    TaskManager.reset()


def register(manager, mode="translate", **overrides):
    metadata = task_metadata(
        ExecutionContext(request_context=_CALLER),
        {
            "type": "polish" if mode == "polish" else "translation",
            "mode": mode,
            "source_key": "source",
            "result_id": "result",
        },
    )
    return manager.register(metadata={**metadata, **overrides})


def control(action, *, runtime=None, **target):
    run = SimpleNamespace(execution=lambda: ExecutionContext(request_context=_CALLER), tasks=runtime)
    params = {"action": action, **target}
    _SCHEMA.validate(params)
    return translation.execute(run, "translation.control", params).data


def status(*, runtime=None, **target):
    run = SimpleNamespace(execution=lambda: ExecutionContext(request_context=_CALLER), tasks=runtime)
    Draft202012Validator(translation.ACTIONS["translation.status"].schema()).validate(target)
    return translation.execute(run, "translation.status", target).data


@pytest.mark.parametrize("action, expected", [("pause", "paused"), ("resume", "running"), ("stop", "cancelled")])
def test_batch_targets_all_modes_across_sources_in_current_launch_only(manager, action, expected):
    parent = register(manager)
    child = register(manager, "polish", parent_task_id=parent)
    mixed = register(manager, "mixed", source_key="second")
    selected = {parent, child, mixed}
    excluded = {
        register(manager, session_id="other-window"),
        register(manager, project_id="different"),
        register(manager, variant_id="different"),
        register(manager, owner_id="other-owner"),
        register(manager, entrypoint="gui"),
        register(manager, type="remote-sync"),
        register(manager, mode="download"),
        register(manager, result_id=""),
    }
    done = register(manager)
    manager.notify_finished(done, True, data={})
    if action == "resume":
        for task_id in selected | excluded:
            assert manager.pause(task_id)
    result = control(action, all_tasks=True)
    assert set(result["affected_task_ids"]) == selected
    assert result["failed_task_ids"] == []
    assert result["task_states"] == dict.fromkeys(selected, expected)
    assert result["action"] == action
    assert {manager.get_status(tid)["status"] for tid in excluded} == {"paused" if action == "resume" else "running"}
    assert manager.get_status(done)["status"] == "completed"
    assert "window" not in repr(result)


def test_implicit_target_is_only_the_unique_translation_root(manager):
    other = register(manager, type="remote-sync")
    parent = register(manager)
    child = register(manager, "polish", parent_task_id=parent)
    assert control("pause")["affected_task_ids"] == [parent]
    assert manager.get_status(child)["status"] == "running"
    another = register(manager, "mixed")
    with pytest.raises(TaskError, match="多个活跃任务"):
        control("stop")
    assert control("stop", task_id=child)["task_id"] == child
    assert manager.get_status(parent)["status"] == "paused"
    assert manager.get_status(another)["status"] == manager.get_status(other)["status"] == "running"


@pytest.mark.parametrize("all_tasks", [True, False])
def test_no_active_translation_returns_empty_report_and_rejects_unrelated_explicit_ids(manager, all_tasks):
    unrelated = register(manager, type="term-sync")
    foreign = register(manager, session_id="foreign")
    report = control("stop", **({"all_tasks": True} if all_tasks else {}))
    assert report == {"affected_task_ids": [], "failed_task_ids": [], "task_states": {}, "action": "stop"}
    for tid in (unrelated, foreign):
        with pytest.raises(TaskError) as error:
            control("stop", task_id=tid)
        assert error.value.code == "TASK_NOT_FOUND"
        assert manager.get_status(tid)["status"] == "running"


@pytest.mark.parametrize("all_tasks", [True, False])
def test_explicit_and_batch_targets_are_mutually_exclusive(manager, all_tasks):
    tid = register(manager)
    with pytest.raises(TaskError) as error:
        control("stop", task_id=tid, all_tasks=all_tasks)
    assert error.value.code == "INVALID_ARGUMENT"
    assert manager.get_status(tid)["status"] == "running"
    assert not _SCHEMA.is_valid({"all_tasks": True})
    assert not _SCHEMA.is_valid({"action": "stop", "all_tasks": "true"})


@pytest.mark.parametrize("all_stale", [False, True])
def test_batch_freezes_ids_and_reports_revision_conflicts_without_retrying(manager, monkeypatch, all_stale):
    first, second = register(manager), register(manager)
    stale = {first, second} if all_stale else {second}
    dispatch = manager.control
    invoked, late = [], []

    def race(task_id, action, *, expected_revision=None):
        invoked.append(task_id)
        if not late:
            late.append(register(manager))
        if task_id in stale:
            manager.update_progress(task_id, {"current": 3})
        return dispatch(task_id, action, expected_revision=expected_revision)

    with monkeypatch.context() as patch:
        patch.setattr(manager, "control", race)
        report = control("pause", all_tasks=True)
    assert invoked == [first, second]
    assert set(report["failed_task_ids"]) == stale
    assert set(report["affected_task_ids"]) == {first, second} - stale
    assert report["task_states"] == {first: "running" if all_stale else "paused", second: "running"}
    assert manager.get_status(late[0])["status"] == "running"


@pytest.mark.parametrize("operation", ["backup", "bidirectional", "reconcile"])
def test_native_sync_requires_opt_in_and_actual_job_type_within_exact_launch_scope(manager, operation):
    native = manager.runtime
    owner = OwnerRef("workbench", "workbench", "p", "v", "window")
    spec = JobSpec(
        f"operation.terminology_sync.{operation}",
        "private line",
        "private plan",
        metadata=(("type", "display alias"), ("token", "private token")),
    )
    mine = native.submit(spec, owner).ref
    native.start(mine, owner)
    native.update_progress(mine, owner, {"current": 3, "total": 10, "stage": "private stage", "message": "private"})
    assert not status()["tasks"]
    with pytest.raises(TaskError) as error:
        control("stop", task_id=mine.job_id)
    assert error.value.code == "TASK_NOT_FOUND"
    protected = []
    for field in ("entrypoint", "owner_id", "session_id", "project_id", "variant_id"):
        foreign = replace(owner, **{field: "foreign"})
        protected.append((native.submit(spec, foreign).ref, foreign))
    for fake_type in ("operation.terminology_sync.backup", "translation"):
        metadata = (("type", fake_type), ("mode", "mixed"), ("source_key", "x"), ("result_id", "x"))
        fake = JobSpec("operation.unrelated", "input", "config", metadata=metadata)
        protected.append((native.submit(fake, owner).ref, owner))
    assert not control("stop", all_tasks=True)["affected_task_ids"]
    listing = status(include_terminology=True)
    assert listing["active_count"] == 1
    (row,) = listing["tasks"]
    assert row["task_id"] == row["job_id"] == mine.job_id
    assert row["run_id"] == mine.run_id and row["mode"] == "terminology_sync"
    assert row["status"] == "running" and row["progress"] == {"current": 3, "total": 10}
    assert "private" not in repr(row) and "window" not in repr(row)
    for ref, _ in protected:
        with pytest.raises(TaskError):
            status(task_id=ref.job_id, include_terminology=True)
    for action in ("pause", "resume"):
        report = control(action, all_tasks=True, include_terminology=True)
        assert report["failed_task_ids"] == [mine.job_id] and not report["affected_task_ids"]
    stopped = control("stop", all_tasks=True, include_terminology=True)
    assert stopped["affected_task_ids"] == [mine.job_id] and stopped["status"] == "cancelling"
    # A running remote worker can still be saving evidence. Its own exit settles cancellation.
    assert not status(task_id=mine.job_id, include_terminology=True)["is_terminal"]
    native.finish_cancelled(mine, owner)
    assert status(task_id=mine.job_id, include_terminology=True)["is_terminal"]
    assert all(native.get(ref, actor).state is JobState.QUEUED for ref, actor in protected)


def test_second_windows_runtime_supplies_sync_jobs_but_translation_control_stays_shared(manager):
    other_window = TaskRuntime(id_generator=UuidGenerator(), clock=SystemClock())
    owner = OwnerRef("workbench", "workbench", "p", "v", "window")
    spec = JobSpec("operation.terminology_sync.backup", "line", "plan")
    foreign = manager.runtime.submit(spec, owner).ref
    mine = other_window.submit(spec, owner).ref
    translation_id = register(manager)
    target = {"runtime": other_window, "include_terminology": True}
    try:
        assert {row["task_id"] for row in status(**target)["tasks"]} == {translation_id, mine.job_id}
        with pytest.raises(TaskError, match="多个活跃任务"):
            control("stop", **target)
        report = control("pause", all_tasks=True, **target)
        assert report["affected_task_ids"] == [translation_id]
        assert report["failed_task_ids"] == [mine.job_id]
        stopped = control("stop", all_tasks=True, **target)
        assert set(stopped["affected_task_ids"]) == {translation_id, mine.job_id}
        assert other_window.get(mine, owner).state is JobState.CANCELLED
        assert manager.runtime.get(foreign, owner).state is JobState.QUEUED
    finally:
        other_window.close()
