"""Retry buttons resume durable requests after provider timeouts."""

from dataclasses import replace
from types import SimpleNamespace

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
import pytest

from tests.ui.tools.smart_assistant.test_request_lifecycle_panel import (
    _requests,
    _until,
    environment,
)
from transbridge.smart_assistant.request_protocol import ROUTING_TOOL
from transbridge.smart_assistant.tool_registry import ToolRegistry
from transbridge.ui.tools.smart_assistant.tool_card import ToolCard

__all__ = ["environment"]


@pytest.mark.parametrize("stage", ["routing", "execution"])
@pytest.mark.parametrize("resume_from_list", [False, True])
def test_timeout_retry_button_resumes_original_work(environment, monkeypatch, stage, resume_from_list):
    chat = environment.panel.chat
    client = environment.client
    if stage == "execution":
        client.tool_goal = "Recover this request"
        tools = ToolRegistry._namespaced_tools["default"]
        monkeypatch.setitem(tools, "get_statistics", replace(tools["get_statistics"], require_confirmation=False))
    original = client.chat_stream_with_tools
    failed = []

    def respond(messages, max_tokens, tools, *args, **kwargs):
        routing = ROUTING_TOOL in {tool.name for tool in tools}
        should_fail = routing if stage == "routing" else bool(tools) and not routing and client.tool_issued
        if should_fail and not failed:
            failed.append(True)
            raise TimeoutError("network timeout with run-hidden-detail")
        return original(messages, max_tokens, tools, *args, **kwargs)

    monkeypatch.setattr(client, "chat_stream_with_tools", respond)
    chat.send_user_message("Recover this request")
    _until(lambda: failed and chat._retry_btn is not None and environment.binding.admission is None)
    assert not any(isinstance(widget, ToolCard) for widget in chat._message_list._owned_widgets)
    notices = [row["content"] for row in chat._message_list._history_snapshot() if row["role"] == "system"]
    assert notices.count("网络连接中断，检查未完成。") == 1
    assert not any("run-hidden-detail" in text for text in notices)
    assert chat._retry_btn.parentWidget().accessibleName() == "网络连接中断，检查未完成。"
    assert chat._retry_btn.accessibleName() == "重试未完成的请求"
    draft = "保留尚未发送的补充要求"
    chat._input_view.set_text(draft)
    before = _requests(environment)
    if stage == "execution":
        assert before[0].pause_reasons
        assert not before[0].terminal
    if resume_from_list:
        if stage == "execution":
            environment.binding.view.control.emit(before[0].request_id, "resume")
        else:
            environment.binding.view.retry_input.emit()
    else:
        QTest.keyClick(chat._retry_btn, Qt.Key.Key_Space)
        assert not chat._retry_btn.isEnabled()
    _until(lambda: _requests(environment) and _requests(environment)[0].terminal)
    requests = _requests(environment)
    assert chat._input_view.input.toPlainText() == draft
    assert len(requests) == 1
    if before:
        assert requests[0].request_id == before[0].request_id
    assert len(environment.service.state(environment.binding.context)["ingress"]) == 1
    if stage == "execution":
        results = [
            message
            for message in chat._conversation.get_transcript()
            if message.get("role") == "tool" and message.get("name") == "get_statistics"
        ]
        assert len(results) == 1
        assert "Offline statistics" in results[0]["content"]
    # A second click on the old button cannot restart completed work.
    chat._retry_btn.click()
    assert _requests(environment) == requests


def test_independent_attempts_keep_separate_notices_and_only_current_retry_works(environment, monkeypatch):
    chat = environment.panel.chat
    attempts = []

    def timeout(*_args, **_kwargs):
        attempts.append(True)
        raise TimeoutError("private diagnostic")

    monkeypatch.setattr(environment.client, "chat_stream_with_tools", timeout)
    chat.send_user_message("再检查一次")
    _until(lambda: chat._retry_btn is not None)
    first = chat._retry_btn
    first.click()
    _until(lambda: chat._retry_btn is not first)
    assert len(attempts) == 2
    first.click()
    assert len(attempts) == 2
    records = chat._message_list._history_snapshot()
    assert sum(row["content"] == "网络连接中断，检查未完成。" for row in records) == 2
    events = environment.service.state(environment.binding.context)["lifecycle_events"]
    failures = [e for e in events if e["operation"] == "routing.failed"]
    assert len({e["references"]["turn_id"] for e in failures}) == 2
    assert all(e["details"]["failure"] == "network" for e in failures)


@pytest.mark.parametrize("fail_save", [False, True])
def test_unknown_outcome_and_unsaved_pause_never_offer_resend(monkeypatch, fail_save):
    from transbridge.application.assistant_feedback import WRITE_UNKNOWN, Failure
    from transbridge.ui.tools.smart_assistant import request_failure

    visible = []
    saved = SimpleNamespace(effects=(SimpleNamespace(status="outcome_unknown"),), dispatches=())

    def record(*_args, **_kwargs):
        if fail_save:
            raise OSError("secret detail")
        return saved

    def submit(save, received, *, context, failed):
        try:
            result = save()
        except OSError as exc:
            failed(exc)
        else:
            received(result)

    monkeypatch.setattr(request_failure, "record_turn_failure", record)
    binding = SimpleNamespace(
        context="current",
        admission=object(),
        batch=None,
        _turn_generation=0,
        release=lambda: None,
        refresh=lambda: None,
        service=object(),
        chat=SimpleNamespace(conversation=SimpleNamespace(get_transcript=lambda: [])),
        facade=SimpleNamespace(add_system_message=visible.append),
        background=SimpleNamespace(submit=submit),
    )
    request_failure.pause_failed_turn(binding, "网络连接中断，检查未完成。", retry=True, reason=Failure.NETWORK)
    if fail_save:
        assert visible == ["网络连接中断，检查未完成。", "未能保存暂停状态，请先核对操作记录。"]
    else:
        assert visible == [WRITE_UNKNOWN]
