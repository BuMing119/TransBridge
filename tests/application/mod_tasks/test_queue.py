"""Cross-action guarantees for the window-local mod task queue."""

from dataclasses import replace
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

from transbridge.application.mod_tasks import catalog, queue as queue_module
from transbridge.application.mod_tasks.queue import Job, Scope, TaskQueue
from transbridge.application.mod_tasks.types import Result, TaskError

_SCOPE = Scope(("codex", "one"), ("project", "variant"), 1, 3)


@pytest.fixture
def queue():
    queue = TaskQueue()
    try:
        yield queue
    finally:
        queue.close()


def _start(queue, identifier, scope=_SCOPE):
    def factory(job):
        def check():
            if job.stopped.is_set():
                raise TaskError("CANCELLED", "已取消")

        return SimpleNamespace(check=check, job=job)

    return queue.start(Job(scope, identifier, "nexus.team"), {}, factory, lambda: None)


def _until(predicate):
    end = monotonic() + 5.0
    while not predicate():
        assert monotonic() < end
        sleep(0.005)


def _wait(queue, identifier, scope=_SCOPE):
    _until(lambda: queue.status(scope, identifier)["status"] != "running")
    return queue.status(scope, identifier)


def test_idempotence_scope_and_one_shot_previews(queue, monkeypatch):
    calls = []

    def execute(run, action, params):
        calls.append(action)
        return Result({"public": 1}, object())

    monkeypatch.setattr(catalog, "execute", execute)
    _start(queue, "id")
    reply = _wait(queue, "id")
    assert _start(queue, "id") == reply
    assert calls == ["nexus.team"] and reply["result"] == {"public": 1}
    allowed = ("nexus.team",)
    with pytest.raises(TaskError):
        queue.previous(_SCOPE, "id", ("nexus.publish",))
    for scope in (
        replace(_SCOPE, owner=("assistant", "one")),
        replace(_SCOPE, project=("project", "different")),
        replace(_SCOPE, generation=4),
        replace(_SCOPE, opened=2),
    ):
        with pytest.raises(TaskError):
            queue.previous(scope, "id", allowed)
        with pytest.raises(TaskError):
            queue.status(scope, "id")
    follow = queue.status(replace(_SCOPE, generation=4), "id", follow=True)
    assert follow["result"] == {"status": "scope_changed"}
    assert queue.previous(_SCOPE, "id", allowed, consume=True).private is not None
    with pytest.raises(TaskError) as error:
        queue.previous(_SCOPE, "id", allowed, consume=True)
    assert error.value.code == "TASK_CONSUMED"


def test_repeated_review_keeps_original_and_does_not_replay_evicted_requests(queue, monkeypatch):
    monkeypatch.setattr(queue_module, "_MAX_HISTORY", 3)
    monkeypatch.setattr(catalog, "execute", lambda *_: Result({}))
    _start(queue, "source")
    _wait(queue, "source")
    for page in range(8):
        _start(queue, str(page))
        _wait(queue, str(page))
        queue.previous(_SCOPE, "source", ("nexus.team",))
    with pytest.raises(TaskError) as error:
        _start(queue, "0")
    assert error.value.code == "TASK_EXPIRED"


def test_revoking_running_task_does_not_hide_unfinished_cleanup_at_shutdown(queue, monkeypatch):
    entered, finish, cleaned = Event(), Event(), Event()

    def execute(*_):
        entered.set()
        assert finish.wait(5)
        return Result({}, cleanup=cleaned.set)

    monkeypatch.setattr(catalog, "execute", execute)
    _start(queue, "slow")
    try:
        assert entered.wait(5)
        queue.revoke(_SCOPE.owner)
        assert not queue.drain()
        with pytest.raises(TaskError):
            _start(queue, "late")
    finally:
        finish.set()
    _until(queue.drain)
    assert cleaned.is_set()
    queue.resume()
    _start(queue, "new")
    assert _wait(queue, "new")["status"] == "completed"


def test_outdated_previews_released_and_not_reused(queue, monkeypatch):
    cleaned = []
    monkeypatch.setattr(queue_module, "_MAX_PREVIEWS", 2)
    monkeypatch.setattr(catalog, "execute", lambda run, *_: Result({}, cleanup=lambda: cleaned.append(run.job.id)))
    for i in ("1", "2", "3"):
        _start(queue, i)
        _wait(queue, i)
    _until(lambda: cleaned == ["1"])
    queue.discard_previews(_SCOPE.project, _SCOPE.opened + 1)
    _until(lambda: cleaned == ["1", "2", "3"])
    with pytest.raises(TaskError):
        _start(queue, "3")


@pytest.mark.parametrize("committed", [True, False])
def test_cancel_observes_actual_commit_boundary(queue, monkeypatch, committed):
    entered, release = Event(), Event()

    def execute(run, *_):
        entered.set()
        assert release.wait(5)
        if not committed:
            run.check()
        return Result({"written": True})

    monkeypatch.setattr(catalog, "execute", execute)
    _start(queue, "id")
    try:
        assert entered.wait(5)
        assert queue.status(_SCOPE, "id", cancel=True)["status"] == "running"
    finally:
        release.set()
    assert _wait(queue, "id")["status"] == ("completed" if committed else "cancelled")


def test_catalogue_and_failure_messages_do_not_forward_raw_payload(queue, monkeypatch, caplog):
    for arguments in ({"token": "secret-canary"}, {"page": False}):
        with pytest.raises(TaskError) as error:
            catalog.validate("nexus.team", arguments)
        assert error.value.code == "INVALID_ARGUMENT" and "secret-canary" not in str(error.value)

    def fail(*_):
        raise RuntimeError("secret-canary")

    monkeypatch.setattr(catalog, "execute", fail)
    _start(queue, "id")
    assert _wait(queue, "id")["error"]["code"] == "TASK_FAILED"
    assert "secret-canary" not in caplog.text + str(queue.status(_SCOPE, "id"))
