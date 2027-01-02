from __future__ import annotations

from functools import partial
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
import pytest

from tests.ui.tools.ai_read_projection_support import wait_for
from tests.ui.tools.test_unified_ai_execution import _request, _task
from transbridge.ui.tools.ai_translator import source_execution
from transbridge.ui.tools.ai_translator._llm_log_viewer import _LLMLogViewer
from transbridge.ui.tools.ai_translator.source_execution import SourceExecutor
from transbridge.ui.tools.ai_translator.task_worker import AiTaskWorker
from transbridge.ui.tools.ai_translator.workflow_log_store import WorkflowLogStore


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def viewer(qapp, tmp_path):
    window = _LLMLogViewer(str(tmp_path))
    window.show()
    window._refresh_timer.setInterval(10)
    qapp.processEvents()
    yield window
    window.close()


def test_log_directory_is_announced_before_source_work_completes(monkeypatch, tmp_path):
    monkeypatch.setattr(source_execution, "WorkflowLogStore", partial(WorkflowLogStore, log_base=tmp_path))
    events = []

    def translate(_executor, task, store):
        assert events == [("ready", task.key, store.log_dir)]
        assert Path(store.log_dir).is_dir()
        store.write_line("translation_call_001", "live model response")
        return SimpleNamespace(failed_count=0)

    monkeypatch.setattr(SourceExecutor, "_translate", translate)
    worker = AiTaskWorker(_request(), (_task(),))
    worker.log_ready.connect(
        lambda key, directory: events.append(("ready", key, directory)), Qt.ConnectionType.DirectConnection
    )
    worker.completed.connect(lambda outcomes: events.append(("done", outcomes)))
    worker.run()
    assert events[0][0] == "ready" and events[1][0] == "done"
    assert events[1][1][0].log_dir == events[0][2]


def test_timer_discovers_new_files_and_updates_current_selection(viewer, tmp_path):
    assert viewer._log_selector.count() == 0
    assert viewer._refresh_status.text() == "自动刷新"
    assert viewer._refresh_status.toolTip() == "上翻阅读时暂停更新正文"
    current = tmp_path / "workflow.log"
    current.write_text("first", encoding="utf-8")
    wait_for(lambda: viewer._log_selector.count() == 1 and viewer._text_edit.toPlainText() == "first")
    assert viewer._log_selector.count() == 1
    assert viewer._text_edit.toPlainText() == "first"
    current.write_text("first\nnew response", encoding="utf-8")
    (tmp_path / "proofread_call_001.log").write_text("other response", encoding="utf-8")
    wait_for(lambda: viewer._log_selector.count() == 2 and viewer._text_edit.toPlainText() == "first\nnew response")
    assert viewer._log_selector.count() == 2
    assert viewer._log_selector.currentData() == str(current)
    assert viewer._text_edit.toPlainText() == "first\nnew response"


def test_selected_live_answer_updates_without_a_directory_scan(viewer, tmp_path):
    viewer._refresh_timer.setInterval(60_000)
    current = tmp_path / "translate_call_001.log"
    current.write_text("[CALL 001]\n[RESPONSE FROM LLM]\n第一段", encoding="utf-8")
    viewer._scan_and_refresh()
    wait_for(lambda: viewer._text_edit.toPlainText().endswith("第一段"))
    assert viewer._log_selector.currentText().startswith("翻译调用 1")
    assert viewer._tab_label("term_call_002.log") == "术语调用 2"
    viewer.hide()
    assert not viewer._answer_timer.isActive()
    viewer.show()
    wait_for(viewer._answer_timer.isActive)
    (tmp_path / "term_call_001.log").write_text("another call", encoding="utf-8")
    with current.open("a", encoding="utf-8") as handle:
        handle.write("第二段")
        handle.flush()
        wait_for(lambda: viewer._text_edit.toPlainText().endswith("第一段第二段"))
        assert viewer._log_selector.count() == 1
        handle.write("\n[END CALL]\n")
    wait_for(lambda: "[END CALL]" in viewer._text_edit.toPlainText())
    assert not viewer._answer_timer.isActive()


def test_unavailable_log_directory_is_announced_before_work(monkeypatch):
    store = SimpleNamespace(log_dir="", close=lambda: None)
    monkeypatch.setattr(source_execution, "WorkflowLogStore", lambda *_args, **_kwargs: store)
    events = []

    def translate(_executor, task, _store):
        assert events == [(task.key, "")]
        return SimpleNamespace(failed_count=0)

    monkeypatch.setattr(SourceExecutor, "_translate", translate)
    worker = AiTaskWorker(_request(), (_task(),))
    worker.log_ready.connect(lambda key, path: events.append((key, path)), Qt.ConnectionType.DirectConnection)
    worker.run()
    assert events == [("first", "")]


def test_scrolled_reader_keeps_content_until_returning_to_tail(viewer, tmp_path, qapp):
    current = tmp_path / "workflow.log"
    old = "".join(f"line {i}\n" for i in range(300))
    current.write_text(old, encoding="utf-8")
    viewer._scan_and_refresh()
    wait_for(lambda: viewer._text_edit.toPlainText() == old)
    scrollbar = viewer._text_edit.verticalScrollBar()
    assert scrollbar.maximum() > 0
    scrollbar.setValue(4)
    current.write_text(old + "new response", encoding="utf-8")
    wait_for(lambda: "有新日志" in viewer._refresh_status.text())
    assert scrollbar.value() == 4
    assert viewer._text_edit.toPlainText() == old
    assert "有新日志" in viewer._refresh_status.text()
    scrollbar.setValue(scrollbar.maximum())
    wait_for(lambda: viewer._text_edit.toPlainText().endswith("new response"))
    assert viewer._text_edit.toPlainText().endswith("new response")
    assert scrollbar.value() == scrollbar.maximum()
    assert viewer._refresh_status.text() == "自动刷新"


def test_unchanged_files_are_not_reread_and_close_stops_timer(viewer, tmp_path, monkeypatch):
    (tmp_path / "workflow.log").write_text("response", encoding="utf-8")
    viewer._scan_and_refresh()
    wait_for(lambda: viewer._text_edit.toPlainText() == "response")

    def unexpected_read(_path):
        pytest.fail("unchanged log was reread")

    monkeypatch.setattr(viewer, "_read_visible_text", unexpected_read)
    QTest.qWait(40)
    viewer.close()
    assert not viewer._refresh_timer.isActive()
    (tmp_path / "second.log").write_text("later", encoding="utf-8")
    QTest.qWait(40)
    assert viewer._log_selector.count() == 1


def test_large_logs_use_bounded_tail_read(tmp_path, monkeypatch):
    monkeypatch.setattr(_LLMLogViewer, "_MAX_VISIBLE_BYTES", 1024)
    current = tmp_path / "large.log"
    current.write_text("earlier\n" * 2000 + "latest response", encoding="utf-8")
    content = _LLMLogViewer._read_visible_text(str(current))
    assert content.startswith("[日志过大")
    assert content.endswith("latest response")
    assert len(content) < 1200


def test_viewer_does_not_expand_a_large_request_archive_on_every_refresh(tmp_path, monkeypatch):
    from transbridge.ui.tools.ai_translator import llm_log_reader

    channel = tmp_path / "proofread_call_001.log"
    channel.write_text(f"[REQUEST ID] {'a' * 32}\n[RESPONSE FROM LLM]\n答复", encoding="utf-8")
    (tmp_path / "events.jsonl").write_text("x" * 2048, encoding="utf-8")
    monkeypatch.setattr(llm_log_reader, "read_requests", lambda _: pytest.fail("unbounded group read"))
    text = llm_log_reader.read_log_tail(str(channel), 1024)
    assert "events.jsonl" in text and text.endswith("答复")


def test_manual_refresh_updates_scrolled_text_and_reopening_restarts_timer(viewer, tmp_path, qapp):
    current = tmp_path / "workflow.log"
    old = "".join(f"line {i}\n" for i in range(300))
    current.write_text(old, encoding="utf-8")
    viewer._scan_and_refresh()
    wait_for(lambda: viewer._text_edit.toPlainText() == old)
    scrollbar = viewer._text_edit.verticalScrollBar()
    scrollbar.setValue(4)
    current.write_text(old + "manual update", encoding="utf-8")
    viewer._refresh_btn.click()
    wait_for(lambda: viewer._text_edit.toPlainText().endswith("manual update"))
    assert viewer._text_edit.toPlainText().endswith("manual update")
    assert scrollbar.value() == 4
    viewer.close()
    assert not viewer._refresh_timer.isActive()
    viewer.show()
    assert viewer._refresh_timer.isActive()


def test_read_error_is_visible_and_recovers(viewer, tmp_path, monkeypatch):
    (tmp_path / "workflow.log").write_text("response", encoding="utf-8")
    original = viewer._read_visible_text

    def fail(_path):
        raise PermissionError("access denied")

    monkeypatch.setattr(viewer, "_read_visible_text", fail)
    viewer._scan_and_refresh()
    wait_for(lambda: "无法读取日志" in viewer._refresh_status.text())
    assert "无法读取日志" in viewer._refresh_status.text()
    monkeypatch.setattr(viewer, "_read_visible_text", original)
    wait_for(lambda: viewer._text_edit.toPlainText() == "response")
    assert viewer._refresh_status.text() == "自动刷新"
