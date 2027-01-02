# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Wait before SDK admission, rechecking ownership after each wakeup."""

from contextlib import closing
from threading import Event
from types import SimpleNamespace

import pytest

from transbridge.application.mod_tasks import catalog, queue as queue_module
from transbridge.application.mod_tasks.queue import Job, Scope, TaskQueue
from transbridge.application.mod_tasks.types import Result, TaskError


@pytest.mark.parametrize("changed", [False, True])
def test_saturated_queue_wakes_for_release_without_duplicating_or_switching(monkeypatch, changed):
    scope = Scope(("workbench", "one"), ("project", "variant"), 1, None)
    monkeypatch.setattr(queue_module, "_MAX_PENDING", 1)
    entered, finish, submitted = Event(), Event(), Event()
    calls = []

    def execute(run, action, params):
        calls.append(run.id)
        if run.id == "one":
            entered.set()
            assert finish.wait(5)
        else:
            submitted.set()
        return Result({})

    def check():
        if finish.is_set() and changed:
            raise TaskError("TARGET_CHANGED", "目标已改变")
        finish.set()

    def factory(job):
        return SimpleNamespace(check=lambda: None, id=job.id)

    monkeypatch.setattr(catalog, "execute", execute)
    with closing(TaskQueue()) as queue:
        queue.start(Job(scope, "one", "nexus.team"), {}, factory, lambda: None)
        try:
            assert entered.wait(5)
            job = Job(scope, "two", "nexus.team")
            if changed:
                with pytest.raises(TaskError) as error:
                    queue.start(job, {}, factory, check)
                assert error.value.code == "TARGET_CHANGED"
                assert calls == ["one"]
            else:
                assert queue.start(job, {}, factory, check)["id"] == "two"
                assert submitted.wait(5)
                assert calls == ["one", "two"]
        finally:
            finish.set()


def test_busy_after_deadline_never_admits_or_runs_the_request(monkeypatch):
    monkeypatch.setattr(queue_module, "_MAX_PENDING", 0)
    monkeypatch.setattr(queue_module, "_ADMISSION_SECONDS", 0)
    scope = Scope(("workbench", "one"), ("project", "variant"), 1, None)
    with closing(TaskQueue()) as queue:
        with pytest.raises(TaskError) as error:
            queue.start(
                Job(scope, "one", "nexus.team"), {}, lambda _: pytest.fail("unexpected admission"), lambda: None
            )
        assert error.value.code == "BUSY"
        with pytest.raises(TaskError) as missing:
            queue.status(scope, "one")
        assert missing.value.code == "TASK_NOT_FOUND"
