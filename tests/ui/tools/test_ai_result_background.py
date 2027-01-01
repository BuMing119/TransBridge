"""Slow result phases must not own the Qt thread or publish after cancellation."""

import threading

from PyQt6.QtCore import QTimer
import pytest

from tests.ui.tools import test_unified_task_progress as fixtures
from tests.ui.tools.test_unified_task_progress import (
    _start,
    _wait_reports,
    _wait_until,
)
from transbridge.application.translation.task_history import TaskHistoryStore
from transbridge.ui.tools.ai_translator import task_result_flow
from transbridge.ui.tools.ai_translator.source_execution import SourceOutcome

make_window = fixtures.make_window
qapp = fixtures.qapp


@pytest.mark.parametrize("phase", ["prepare_outcomes", "prepare_application"])
def test_cancel_and_close_remain_responsive_during_result_preparation(qapp, make_window, monkeypatch, phase):
    window, session, _ = make_window()
    entered, release = threading.Event(), threading.Event()
    operation = getattr(task_result_flow, phase)
    threads, pulses = [], []

    def blocked(*args):
        threads.append(threading.get_ident())
        entered.set()
        if not release.wait(5):
            raise TimeoutError("result preparation test did not release worker")
        return operation(*args)

    monkeypatch.setattr(task_result_flow, phase, blocked)
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: pulses.append(True))
    timer.start()
    try:
        worker = _start(window, session)
        worker.publish(tuple(SourceOutcome(task) for task in session.tasks))
        _wait_until(lambda: entered.is_set() and len(pulses) >= 3)
        assert threads == [threads[0]] and threads[0] != threading.get_ident()
        assert window.run.result_preparation.busy and session.commits == 0
        window.show()
        window.close()
        assert not window.isVisible()
        window.run.cancel()
        assert window.run.cancelled and session.commits == 0
    finally:
        release.set()
        timer.stop()
        _wait_reports(qapp, window)
    assert window.run.state == "cancelled" and session.commits == 0
    record = TaskHistoryStore(session.history_dir).load(window.request.run_id)
    assert record["state"] == "cancelled" and not record["applied"]


def test_version_change_after_commit_keeps_applied_evidence_and_reports_error(qapp, make_window, monkeypatch):
    window, session, _ = make_window()
    entered, release = threading.Event(), threading.Event()
    operation = task_result_flow.prepare_merge_receipt

    def blocked(*args):
        entered.set()
        if not release.wait(5):
            raise TimeoutError("applied projection test did not release worker")
        return operation(*args)

    monkeypatch.setattr(task_result_flow, "prepare_merge_receipt", blocked)
    try:
        worker = _start(window, session)
        worker.publish(tuple(SourceOutcome(task) for task in session.tasks))
        _wait_until(entered.is_set)
        assert session.commits == 1

        def switched():
            raise RuntimeError("活动版本已变化")

        monkeypatch.setattr(session, "finish", switched)
    finally:
        release.set()
        _wait_reports(qapp, window)
    assert window.run.state == "failed" and "已确认合并结果" in window.status.text()
    assert "原工程版本" in window.status.text()
    assert window.run.blocked and not window.run.can_apply_success
    assert "已应用 2 条" in window.run.completion.current_notice()["text"]
    window.run.apply_results()
    assert session.commits == 1
    assert len(window.run.entries.applied_keys) == 2
    assert TaskHistoryStore(session.history_dir).load(window.request.run_id)["applied"]


@pytest.mark.parametrize("failure", ["missing", "projection"])
def test_missing_merge_receipt_cannot_mark_requested_results_applied(qapp, make_window, monkeypatch, failure):
    window, session, _ = make_window()
    calls = []

    def missing(keys, **callbacks):
        calls.append(keys)
        callbacks["on_success"](None)

    def projection(*_):
        raise RuntimeError("private diagnostic")

    if failure == "missing":
        monkeypatch.setattr(session, "apply_entries_async", missing)
    else:
        monkeypatch.setattr(task_result_flow, "prepare_merge_receipt", projection)
    worker = _start(window, session)
    worker.publish(tuple(SourceOutcome(task) for task in session.tasks))
    _wait_reports(qapp, window)
    assert not window.run.entries.applied_keys
    assert window.run.blocked and window.run.runtime_binding.is_failed
    assert not window.run.can_apply_success and not window.run.can_retry
    assert "无法确认译文是否已合并" in window.run.status
    assert "private diagnostic" not in window.run.status
    notice = window.run.completion.current_notice()
    assert notice["title"] == "合并结果待核对" and "待合入" not in notice["text"]
    window.run.apply_results()
    window.run.retry()
    window.run.cancel()
    assert window.run.state == "failed" and window.run.worker is None
    assert len(calls) + session.commits == 1
    assert not window.preview_button.isEnabled() and not window.retry_button.isEnabled()
    window._open_report()
    report = window._dialogs[-1]
    _wait_until(lambda: not report._projecting)
    assert "无法确认译文是否已合并" in report.project_status.text()
    window._open_merge_review()
    assert window._dialogs[-1] is report
    report.close()
