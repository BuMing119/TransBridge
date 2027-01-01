"""Regression coverage for useful process events, separate from LLM diagnostics."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from tests.ui.tools import test_unified_task_progress as support
from transbridge.ai_translator.activity import ActivityKind, ActivityMessage, batch_message
from transbridge.ui.tools.ai_translator.source_execution import SourceExecutor
from transbridge.ui.tools.ai_translator.task_activity import ActivityBatch, concise_event
from transbridge.ui.tools.ai_translator.task_activity_panel import TaskActivityPanel
from transbridge.ui.tools.ai_translator.task_feedback import TaskFeedback
from transbridge.ui.tools.ai_translator.workflow_log_store import WorkflowLogStore

qapp = support.qapp


@pytest.mark.parametrize(
    ("message", "kind"),
    [
        ("❌ 失败与重试", ActivityKind.STAGE),
        ("✅ 已完成", ActivityKind.ERROR),
        ("Saved", ActivityKind.WARNING),
        ("[3] ⚠ 模型请求失败", ActivityKind.RETRY),
    ],
)
def test_activity_kind_is_independent_of_language_icons_and_batch_prefixes(message, kind):
    event = concise_event(ActivityMessage(message, kind, batch=6))
    assert event is not None and event.kind == kind and event.batch == 6
    assert event == message


def test_legacy_messages_have_no_authority_over_event_kind_or_batch():
    event = concise_event("[3] ❌ 失败，准备重试")
    assert event.kind is ActivityKind.STAGE and event.batch is None
    assert concise_event("[3] ❌ API 调用失败（12 条）: timeout https://private/key") is None
    assert concise_event("恢复记录保存失败：D:/private/data") is None


@pytest.mark.parametrize(
    "message",
    ["[3] 已完成：", "[3] 开始翻译：", "术语匹配时长:0.02 s", "任务3：name", "翻译词条数：12", "Name -> 译文"],
)
def test_per_batch_noise_does_not_enter_activity(message):
    assert concise_event(message) is None


def test_kind_time_and_batch_survive_repeated_boundary_normalization():
    event = ActivityMessage("内容过长，缩小后继续", ActivityKind.RETRY, occurred_at=datetime(2026, 10, 26, tzinfo=UTC))
    event = batch_message(7, event)
    normalized = concise_event(concise_event(event))
    assert (normalized.kind, normalized.batch, normalized.occurred_at) == (event.kind, 7, event.occurred_at)
    assert isinstance(normalized, str)
    assert concise_event(batch_message(1, ActivityMessage("匹配耗时", ActivityKind.DETAIL))) is None


def test_source_activity_retains_protected_detail_only_in_workflow_log(tmp_path):
    events = []
    executor = SimpleNamespace(config=SimpleNamespace(api_key="test-key-123456"), log=lambda *args: events.append(args))
    store = WorkflowLogStore(None, workflow="测试", log_dir=tmp_path)
    detail = ActivityMessage("private test-key-123456\nAuthorization: Bearer fake-123456", ActivityKind.DETAIL)
    warning = ActivityMessage("Stage retained", ActivityKind.WARNING)
    try:
        SourceExecutor._activity(executor, "a", store, batch_message(3, detail))
        SourceExecutor._activity(executor, "a", store, batch_message(3, warning))
    finally:
        store.close()
    text = (tmp_path / "workflow.log").read_text(encoding="utf-8")
    assert "[3] private" in text and "123456" not in text
    assert events == [("a", warning)] and events[0][1].kind is ActivityKind.WARNING and events[0][1].batch == 3


def test_compact_activity_groups_repeats_and_keeps_source_and_batch(qapp):
    panel = TaskActivityPanel()
    panel.show()
    try:
        event = ActivityMessage("请求失败，结束后可重试", ActivityKind.ERROR, batch=2)
        panel.append(ActivityBatch((("A.esp", event), ("A.esp", event), ("B.esp", event))))
        lines = panel.logs.toPlainText().splitlines()
        assert len(lines) == 2
        assert "A.esp · 第 3 批" in lines[0] and "连续 2 次" in lines[0]
        assert "B.esp · 第 3 批" in lines[1] and "连续" not in lines[1]
        assert not panel.logs.isVisible()
        panel.append("已进入下一阶段")
        panel.toggle.click()
        assert panel.logs.isVisible() and "B.esp" in panel.logs.toPlainText()
    finally:
        panel.close()


def test_buffer_pressure_preserves_warning_before_completion(qapp):
    batches = []
    feedback = TaskFeedback(
        progress=lambda *args: None, project_progress=lambda _: None, log_batch=batches.append, max_logs=3
    )
    feedback.log("A", ActivityMessage("本批未完成，请检查结果", ActivityKind.WARNING, batch=8))
    for index in range(20):
        feedback.log("B", f"阶段 {index} 完成")
    feedback.finish(lambda: None)
    events = [(source, event) for batch in batches for source, event in batch]
    assert any(source == "A" and event.kind == ActivityKind.WARNING and event.batch == 8 for source, event in events)
    panel = TaskActivityPanel()
    try:
        panel.append(ActivityBatch((source, concise_event(event)) for source, event in events))
        assert "A · 第 9 批" in panel.logs.toPlainText()
        panel.append(ActivityBatch(("B", ActivityMessage(f"阶段 {index} 完成")) for index in range(600)))
        assert panel.logs.document().blockCount() == 500
        assert "阶段 599 完成" in panel.logs.toPlainText()
    finally:
        panel.close()


def test_elapsed_and_unchanged_progress_do_not_invent_a_stall_or_eta(qapp):
    panel = TaskActivityPanel()
    run = SimpleNamespace(progress=(0, 10, "翻译"), rows={}, status="运行中", running=True, completion_received=False)
    panel._clock = lambda: 100.0
    panel._started = 100.0
    try:
        panel.observe(run)
        panel._clock = lambda: 140.0
        panel.observe(run)
        assert panel.timing.text() == "用时 0 分 40 秒"
        run.progress = (1, 10, "翻译")
        panel.observe(run)
        assert panel.timing.text() == "用时 0 分 40 秒"
        run.running = False
        panel.observe(run)
        assert not panel.timer.isActive()
        panel._clock = lambda: 200.0
        panel.observe(run)
        assert panel.elapsed_text() == "用时 0 分 40 秒"
    finally:
        panel.timer.stop()
        panel.close()
