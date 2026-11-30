from unittest.mock import Mock

from PyQt6.QtWidgets import QMessageBox

from tests.ui.tools import test_unified_task_progress as support
from transbridge.ui.tools.ai_translator.source_execution import SourceOutcome

qapp = support.qapp
make_window = support.make_window


def test_staged_notice_precedes_explicit_save_and_saved_notice_is_not_duplicated(qapp, make_window, monkeypatch):
    window, session, _ = make_window()
    notices, callbacks = [], {}
    window.run.completion_notice.connect(notices.append)

    def save(**handlers):
        session.is_busy = True
        callbacks.update(handlers)

    monkeypatch.setattr(session, "save_translation", save)
    worker = support._start(window, session)
    outcomes = tuple(SourceOutcome(task) for task in session.tasks)
    worker.publish(outcomes)
    support._wait_reports(qapp, window)
    assert not callbacks and not session.project_saved and session.can_save
    assert len(notices) == 1 and "项目尚未保存" in notices[0]["text"]

    window.save_button.click()
    support._wait_until(lambda: bool(callbacks))
    assert len(notices) == 1 and session.is_busy
    assert "正在保存" in window.save_status.text()
    session.saved = session.project_saved = True
    session.is_busy = False
    callbacks["on_success"]({})
    support._wait_reports(qapp, window)
    assert len(notices) == 2 and "项目已保存" in notices[1]["text"]
    worker.completed.emit(outcomes)
    window.run.completion.notify()
    support._wait_reports(qapp, window)
    assert len(notices) == 2


def test_retry_discards_previous_attempt_pending_save_error(qapp, make_window, monkeypatch):
    window, session, _ = make_window()
    notices = []
    window.run.completion_notice.connect(notices.append)
    window.run.completion._timer.setInterval(60_000)
    monkeypatch.setattr(session, "save_translation", lambda **handlers: handlers["on_error"]("disk full"))
    worker = support._start(window, session)
    worker.publish((SourceOutcome(session.tasks[0]), SourceOutcome(session.tasks[1], error="network")))
    support._wait_until(lambda: window.run.completion.pending is not None)
    window.run.save()
    support._wait_until(lambda: window.run.completion.pending[1] == "disk full")
    window.run.retry()
    support._wait_until(lambda: window.run.worker is not None)
    assert window.run.completion.pending is None
    assert not window.run.completion._timer.isActive()
    assert not notices
    window.run.completion._timer.setInterval(25)


def test_running_log_opens_before_completion_and_retry_cannot_open_old_log(qapp, make_window, monkeypatch, tmp_path):
    from transbridge.ui.tools.ai_translator import _llm_log_viewer

    window, session, _ = make_window()
    worker = support._start(window, session)
    log_dir = tmp_path / "attempt-one"
    log_dir.mkdir()
    viewer = Mock(wraps=_llm_log_viewer._LLMLogViewer)
    monkeypatch.setattr(_llm_log_viewer, "_LLMLogViewer", viewer)
    worker.source_started.emit("first")
    worker.log_ready.emit("first", str(log_dir))
    window.log_button.click()
    viewer.assert_called_once_with(str(log_dir))
    assert not window.run.completion_received
    worker.publish(tuple(SourceOutcome(task, error="request failed", log_dir=str(log_dir)) for task in session.tasks))
    support._wait_reports(qapp, window)
    window.run.retry()
    support._wait_until(lambda: window.run.worker is not None)
    window.log_button.click()
    assert viewer.call_count == 1
    assert isinstance(window._dialogs[-1], QMessageBox)
    assert "等待日志" in window._dialogs[-1].text()
    worker.log_ready.emit("first", "stale-path")
    assert window.run.log_paths["first"] is None


def test_completion_dialog_offers_retry_for_failed_entries(qapp, make_window):
    window, session, _ = make_window()
    worker = support._start(window, session)
    worker.publish((SourceOutcome(session.tasks[0]), SourceOutcome(session.tasks[1], error="request failed")))
    support._wait_reports(qapp, window)
    dialog = window._dialogs[-1]
    assert isinstance(dialog, QMessageBox)
    assert "项目尚未保存" in dialog.text() and "失败 1 条" in dialog.text()
    assert {button.text() for button in dialog.buttons()} == {"查看结果", "重试这 1 条", "保存项目", "关闭"}


def test_external_save_updates_open_outcome_without_reopening_a_dismissed_one(qapp, make_window):
    for dismiss in (False, True):
        window, session, _ = make_window()
        worker = support._start(window, session)
        worker.publish(tuple(SourceOutcome(task) for task in session.tasks))
        support._wait_reports(qapp, window)
        before = window._dialogs[-1]
        if dismiss:
            before.reject()
        session.external_project_saved = True
        session.project_saved_signal.emit()
        support._wait_reports(qapp, window)
        after = window._dialogs[-1]
        assert not window.isVisible()
        if dismiss:
            assert after is before and not after.isVisible()
            window.reopen()
            after = window._dialogs[-1]
        assert after.isVisible() and "项目已保存" in after.text()
        assert {button.text() for button in after.buttons()} == {"查看结果", "完成"}
