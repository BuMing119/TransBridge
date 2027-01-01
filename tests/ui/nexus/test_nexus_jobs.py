from types import SimpleNamespace

from PyQt6.QtCore import QObject
from PyQt6.QtWidgets import QApplication
import pytest

from transbridge.application.nexus.contracts import NexusError
from transbridge.application.nexus.journal import ReleaseRecord, ReleaseStep
from transbridge.application.tasks import (
    CallbackThreadBackend,
    JobState,
    OwnerRef,
    TaskRuntime,
    activity_from_snapshot,
)
from transbridge.bootstrap.adapters import SystemClock, UuidGenerator
from transbridge.ui.nexus.jobs import NexusJobs
from transbridge.ui.shell.task_center.panel import _activity_label


@pytest.fixture
def queue():
    pending = []
    tasks = TaskRuntime(
        clock=SystemClock(),
        id_generator=UuidGenerator(),
        backend=CallbackThreadBackend(lambda _run_id, work: pending.append(work)),
    )
    owner = OwnerRef("window", "gui")
    state = SimpleNamespace(generation=1, pending=pending, results=[], errors=[], events=[])
    events = tasks.subscribe(state.events.append)
    window = QObject()
    jobs = NexusJobs(window, tasks, lambda: owner, lambda: state.generation)

    def submit(work, *, kind="nexus.query"):
        return jobs.submit("合成任务", work, state.results.append, state.errors.append, job_type=kind)

    state.submit = submit
    state.snapshots = lambda: tasks.list(owner)
    state.close = jobs.close
    try:
        yield state
    finally:
        jobs.close()
        events.close()
        tasks.close()


def test_window_account_switch_fences_workers_and_queued_completions_but_not_offline_packages(queue):
    seen = []
    for kind in ("nexus.query", "nexus.query", "nexus.package"):
        queue.submit(lambda *_, k=kind: seen.append(k) or k, kind=kind)
    queue.pending.pop(0)()
    queue.generation += 1
    for run in queue.pending:
        run()
    QApplication.processEvents()
    assert seen == ["nexus.query", "nexus.package"]
    assert queue.results == ["nexus.package"]
    assert not queue.errors


def test_detaching_window_does_not_cancel_or_deliver_to_dead_controls(queue):
    queue.submit(lambda *_: "remains in journal", kind="nexus.release")
    queue.close()
    queue.pending.pop()()
    QApplication.processEvents()
    assert queue.snapshots()[0].state == JobState.COMPLETED
    assert queue.results == queue.errors == []


def test_progress_in_task_center_and_cancellation(queue):
    def worker(cancelled, progress):
        progress("等待服务处理", 2, 3)
        before = activity_from_snapshot(queue.snapshots()[0])
        assert "等待服务处理 2/3" in _activity_label(before)
        cancel()
        assert cancelled()
        raise NexusError("无法继续")

    cancel = queue.submit(worker)
    queue.pending.pop()()
    cancel()
    QApplication.processEvents()
    assert queue.snapshots()[0].state == JobState.CANCELLED
    assert queue.errors == ["任务已取消。"]


@pytest.mark.parametrize("error", [NexusError("key=private&expires=17303"), OSError("https://a/?sig=private")])
def test_task_diagnostics_are_isolated_before_runtime_observers_receive_them(queue, error):
    def worker(cancelled, progress):
        progress("X-Amz-Signature=private", 0, 0)
        raise error

    queue.submit(worker)
    queue.pending.pop()()
    QApplication.processEvents()
    assert queue.snapshots()[0].state == JobState.FAILED
    assert queue.errors and "private" not in repr((queue.errors, queue.events))
    if isinstance(error, OSError):
        assert "文件位置" in queue.errors[0]


@pytest.mark.parametrize("kind, hint", [("nexus.query", "合成任务"), ("nexus.release", "先查看发布记录")])
def test_unexpected_error_identifies_the_action_and_avoids_retrying_an_uncertain_upload(queue, kind, hint):
    def worker(*_):
        raise RuntimeError("https://a/?sig=private")

    queue.submit(worker, kind=kind)
    queue.pending.pop()()
    QApplication.processEvents()
    assert hint in queue.errors[0]
    assert "private" not in repr((queue.errors, queue.events))


@pytest.mark.parametrize(
    ("file", "log", "expected", "label"),
    [
        ("unknown", "pending", JobState.FAILED, "失败"),
        ("done", "unknown", JobState.COMPLETED, "部分完成"),
        ("done", "done", JobState.COMPLETED, "已完成"),
    ],
)
def test_journal_evidence_controls_terminal_outcome_and_record_survives_failure(queue, file, log, expected, label):
    def worker(cancelled, progress):
        steps = (ReleaseStep("file", file, 1), ReleaseStep("changelog", log, 1))
        return ReleaseRecord("logical", progress.run_id, None, steps, 1, 1)

    queue.submit(worker, kind="nexus.release")
    queue.pending.pop()()
    QApplication.processEvents()
    snapshot = queue.snapshots()[0]
    assert snapshot.state == expected
    assert _activity_label(activity_from_snapshot(snapshot)) == label
    assert queue.results[0].run_id == snapshot.ref.run_id
    assert not queue.errors
