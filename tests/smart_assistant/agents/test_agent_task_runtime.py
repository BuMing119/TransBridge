from dataclasses import replace
from threading import Event

import pytest

from tests.smart_assistant.test_request_execution import setup as request_setup
from transbridge.application.assistant_agents.models import AgentResult
from transbridge.application.assistant_requests.models import AssistantExecutionRef, Delegation, ExecutionDispatch
from transbridge.application.assistant_requests.task_controls import request_task_control
from transbridge.application.tasks import JobState, RuntimeTaskProjection, TaskAccessError
from transbridge.smart_assistant.agents.agent_task_runtime import AgentTaskRuntime
from transbridge.smart_assistant.tools.request_task_control import control_request_tasks

setup = request_setup


def _reserve(setup, dispatch_id="dispatch"):
    _, context, _, _, manager = setup
    return AgentTaskRuntime(manager.runtime, context).reserve("request", 1, dispatch_id, "investigate")


def test_discarded_reservation_never_starts_and_terminal_before_start_delivers_once(setup):
    runtime = setup[-1].runtime
    task = _reserve(setup)
    assert runtime.get(task.ref, task.owner).state == JobState.QUEUED
    task.discard()
    assert runtime.get(task.ref, task.owner).state == JobState.CANCELLED
    with pytest.raises(RuntimeError):
        task.start(lambda _: pytest.fail("discarded work"), lambda *_: pytest.fail("unaccepted callback"))
    task = _reserve(setup, "later")
    task.cancel()
    terminal = []
    task.start(lambda _: pytest.fail("cancelled work"), lambda state, result: terminal.append((state.state, result)))
    assert terminal == [(JobState.CANCELLED, None)]


@pytest.mark.parametrize(
    "status, state",
    [("completed", JobState.COMPLETED), ("partial", JobState.COMPLETED), ("failed", JobState.FAILED)],
)
def test_result_staged_before_the_runtime_publishes_one_terminal(setup, status, state):
    task = _reserve(setup)
    done = Event()
    deliveries = []
    result = AgentResult(status)

    def finish(snapshot, value):
        deliveries.append((snapshot.state, value))
        done.set()

    task.start(lambda _: result, finish)
    assert done.wait(3)
    with pytest.raises(RuntimeError):
        task.start(lambda _: result, finish)
    task.cancel()
    assert deliveries == [(state, result)]


def test_backend_start_failure_leaves_one_terminal_receipt(setup, monkeypatch):
    task = _reserve(setup)
    terminal = []

    def fail(_self, _run_id, _target):
        raise RuntimeError("unavailable")

    monkeypatch.setattr("transbridge.application.tasks.ThreadBackend.start", fail)
    task.start(lambda _: pytest.fail("not started"), lambda snapshot, value: terminal.append((snapshot.state, value)))
    assert terminal == [(JobState.FAILED, None)]


def _admit(setup, tasks, *, goals=None):
    service, context, gate, _, _ = setup
    request = gate.current_request()
    scope = (("owner_id", context.owner_id), ("session_id", context.session_id))
    dispatches = []
    for identity, task in tasks.items():
        execution = AssistantExecutionRef("request", 1, ("write",), "attempt", identity, "turn", context.session_id)
        grant = Delegation(
            "batch", request.lease_epoch, "scope", (goals or {}).get(identity, "investigate"), ("read_entries",)
        )
        dispatches.append(ExecutionDispatch(identity, execution, task.job_id, task.run_id, delegation=grant))

    def publish(state):
        state["requests"] = [replace(request, scope=scope, dispatches=tuple(dispatches)).to_dict()]

    service.transact(context, publish)


def test_parent_resume_preserves_independent_pause_and_client_cancellation_is_per_run(setup):
    service, context, gate, _, manager = setup
    runtime = manager.runtime
    first, second = _reserve(setup, "one"), _reserve(setup, "two")
    _admit(setup, {"one": first, "two": second})
    projection = RuntimeTaskProjection(runtime)
    projection.set_request_control(request_task_control(service, runtime))
    release, finished1, finished2 = Event(), Event(), Event()
    cancelled = []

    def work(token):
        assert release.wait(5)
        token.raise_if_cancelled()
        return AgentResult("completed")

    first.bind_cancel(lambda: cancelled.append("one"))
    second.bind_cancel(lambda: cancelled.append("two"))
    first.start(work, lambda *_: finished1.set())
    second.start(work, lambda *_: finished2.set())
    try:
        assert projection.control(first.ref, first.owner, "pause").accepted
        assert not first.progress(current=2)
        assert second.progress(current=1)
        assert dict(runtime.get(second.ref, second.owner).progress) == {"current": 1}
        assert service.state(context)["agent_controls"][first.run_id] == {"paused": True, "cancelled": False}
        assert not gate.current_request().items[0].waiting_reasons
        paused = service.command(context, "request", "pause", 1)
        assert control_request_tasks(manager, service, context, paused, "pause") == (second.job_id,)
        assert not projection.control(first.ref, first.owner, "resume").accepted
        resumed = service.command(context, "request", "resume", 1)
        assert control_request_tasks(manager, service, context, resumed, "resume") == (second.job_id,)
        assert runtime.get(first.ref, first.owner).state == JobState.PAUSED
        assert runtime.get(second.ref, second.owner).state == JobState.RUNNING
        assert projection.control(first.ref, first.owner, "resume").accepted
        assert projection.control(first.ref, first.owner, "cancel").accepted
        assert not first.progress(current=3)
        assert cancelled == ["one"]
        assert service.state(context)["agent_controls"] == {first.run_id: {"paused": False, "cancelled": True}}
    finally:
        release.set()
    assert finished1.wait(3) and finished2.wait(3)
    assert runtime.get(first.ref, first.owner).state == JobState.CANCELLED
    assert runtime.get(second.ref, second.owner).state == JobState.COMPLETED
    assert not second.progress(current=4)


def test_missing_or_conflicting_delegation_owner_cannot_use_ordinary_control_fallback(setup):
    service, _, _, _, manager = setup
    task = _reserve(setup)
    control = request_task_control(service, manager.runtime)
    with pytest.raises(TaskAccessError):
        control(task.ref, task.owner, "cancel")
    _admit(setup, {"wrong-dispatch": task})
    with pytest.raises(TaskAccessError):
        control(task.ref, task.owner, "cancel")
    assert manager.runtime.get(task.ref, task.owner).state == JobState.QUEUED
    task.discard()
