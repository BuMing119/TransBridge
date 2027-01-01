"""Use real guards and graph execution to count decisions and resulting side effects."""

from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMessageBox
import pytest

from tests.ui.tools.smart_assistant.test_confirmation_lifecycle import _APP, _view
from tests.ui.tools.smart_assistant.test_request_lifecycle_panel import _requests, _until, environment
from transbridge.infra.llm_tool_calling import LlmToolCall, LlmTurn
from transbridge.smart_assistant.guardrails.permission import PermissionGuard
from transbridge.smart_assistant.session_controller import SessionController
from transbridge.smart_assistant.tool_execution_handler import ToolExecutionHandler
from transbridge.smart_assistant.tool_registry import ToolRegistry, ToolSpec
from transbridge.smart_assistant.tools.base import ToolResult
from transbridge.smart_assistant.tools.task_manager import TaskManager
from transbridge.smart_assistant.undo_notices import undo_notices
from transbridge.ui.tools.smart_assistant.plan_execution_binding import PlanExecutionBinding

__all__ = ["environment"]


def test_card_preparation_failure_releases_turn_without_exposing_account_data(environment, monkeypatch):
    chat = environment.panel.chat
    environment.client.tool_goal = "查询受限信息"
    notices = []
    monkeypatch.setattr(chat._message_list, "add_system_message", notices.append)

    def unavailable(*_):
        raise ValueError("private-target")

    monkeypatch.setattr(chat._tool_handler, "prepare_card", unavailable)
    chat.send_user_message(environment.client.tool_goal)
    _until(lambda: bool(notices))
    assert chat._controller.state.value == "idle"
    assert environment.binding.admission is None
    assert _requests(environment)[0].pause_reasons
    assert notices == ["未能处理这项操作，请核对工程和操作记录。"]


def test_chat_read_plan_pause_and_retry_do_not_broadcast_identifiers(environment, monkeypatch):
    from transbridge.ui.tools.smart_assistant.plan_card import PlanCard

    client, chat = environment.client, environment.panel.chat
    client.tool_goal = "查询统计信息"
    original = client.chat_stream_with_tools
    entered, release = Event(), Event()
    attempts, notices, retries = [], [], []

    def read(_args, _ctx):
        attempts.append(True)
        if len(attempts) == 1:
            entered.set()
            assert release.wait(5)
            return ToolResult.fail("internal-read-timeout", error_category="network")
        return ToolResult.ok("internal-read-success")

    def respond(*args, **kwargs):
        reply = original(*args, **kwargs)
        if reply.tool_calls and reply.tool_calls[0].name == "get_statistics":
            step = {"id": 91, "tool": "get_statistics", "args": {}, "depends_on": []}
            return LlmTurn(
                tool_calls=(LlmToolCall("internal-plan-call", "propose_plan", {"steps": [step]}),),
                stop_reason="tool_calls",
            )
        return reply

    spec = ToolSpec("get_statistics", "统计信息", "查询统计信息", {}, execute=read)
    monkeypatch.setitem(ToolRegistry._namespaced_tools["default"], spec.name, spec)
    monkeypatch.setattr(client, "chat_stream_with_tools", respond)
    monkeypatch.setattr(chat._message_list, "add_system_message", notices.append)
    try:
        chat.send_user_message(client.tool_goal)
        _until(entered.is_set, diagnostic=lambda: (notices, _requests(environment)))
        engine = chat._plan_execution.engine
        engine.on_step_retrying(lambda *args: retries.append(args))
        runtime = chat._plan_execution._runtimes[engine]
        assert TaskManager().pause(runtime.task_id)
        _APP.processEvents()
        assert TaskManager().resume(runtime.task_id)
        release.set()
        _until(lambda: _requests(environment)[0].terminal, diagnostic=lambda: (notices, _requests(environment)))
        assert len(attempts) == 2 and retries == [(91, 1)]
        assert not any(isinstance(widget, PlanCard) for widget in chat._message_list._owned_widgets)
        assert not notices
    finally:
        release.set()


@pytest.mark.parametrize("automatic", [False, True])
@pytest.mark.parametrize("permission", ["write", "admin"])
@pytest.mark.parametrize("outcome", ["decline", "success", "unknown"])
def test_mixed_plan_uses_one_decision_and_rejects_replay(tmp_path, monkeypatch, automatic, permission, outcome):
    TaskManager.reset()
    reads, writes, dialogs, messages = [], [], [], []
    approve = outcome != "decline"

    def execute(_args, _context):
        writes.append(True)
        if outcome == "unknown":
            return ToolResult.fail("internal-run-secret", error_code="OUTCOME_UNKNOWN")
        return ToolResult.ok("internal-run-secret")

    read = ToolSpec("read_tool", "查询词条", "read", {}, execute=lambda *_: reads.append(True) or ToolResult.ok())
    write = ToolSpec(
        "write_tool", "保存修改", "write", {}, execute=execute, permission=permission, require_confirmation=True
    )
    monkeypatch.setattr(ToolRegistry, "_namespaced_tools", {"default": {read.name: read, write.name: write}})
    request = [{"id": 1, "tool": read.name}, {"id": 2, "tool": write.name, "depends_on": [1]}]
    warnings = list(undo_notices(request))
    conversation = Mock()
    app = SimpleNamespace(project_path=tmp_path)
    handler = ToolExecutionHandler(app, conversation)
    handler._middlewares = [PermissionGuard(enable_admin_confirm=False)]
    view, parent, _, cards = _view(lambda: plan.engine)
    controller = SessionController(
        tool_handler=handler,
        on_execute_plan=lambda steps: plan.start(steps, view),
        on_present_plan_card=view.add_plan_card,
        on_system_message=messages.append,
    )
    controller.auto_mode = automatic
    plan = PlanExecutionBinding(
        context=app,
        controller=lambda: controller,
        middlewares=handler.ensure_middlewares,
        observability=Mock(),
        conversation=conversation,
        hide_thinking=Mock(),
        system_message=messages.append,
        execution_context=handler.build_execution_context,
    )
    view._plan_confirmed = lambda steps: plan.confirm(steps, view)
    view._plan_cancelled = plan.cancel

    def decide(_parent, _title, text, *_args):
        dialogs.append(text)
        return QMessageBox.StandardButton.Yes if approve else QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", decide)
    try:
        controller.handle_user_message("请检查后保存")
        controller.handle_llm_response({"mode": "plan", "steps": request})
        if permission == "write":
            (card,) = cards
            assert not writes and not reads
            card.resize(300, 410)
            card.show()
            button = card._exec_btn if approve else card._cancel_btn
            button.setFocus()
            _APP.processEvents()
            assert card.width() == 300 and card.rect().contains(button.geometry())
            QTest.keyClick(button, Qt.Key.Key_Space)
            assert not card._exec_btn.isEnabled() and not card._cancel_btn.isEnabled()
            card.confirmed.emit(request)
        if approve or permission == "admin":
            _until(lambda: conversation.add_plan_result.called, diagnostic=lambda: messages)
            assert reads == [True]
            assert conversation.add_plan_result.call_args.kwargs["success"] is (outcome == "success")
            if outcome == "unknown":
                from transbridge.application.assistant_feedback import WRITE_UNKNOWN

                assert controller.state == controller.State.IDLE
                assert messages == warnings + ([] if cards else [WRITE_UNKNOWN])
                if cards:
                    assert WRITE_UNKNOWN in cards[0]._step_items[2].text()
        assert len(cards) + len(dialogs) == 1
        assert writes == ([True] if approve else [])
        assert all("write_tool" not in text and "internal-run-secret" not in text for text in dialogs + messages)
        if cards:
            assert "internal-run-secret" not in cards[0]._step_items[2].toolTip()
            if outcome == "success":
                assert "操作已完成" in cards[0]._step_items[2].text()
            elif outcome == "decline":
                assert messages == warnings + ["操作已取消"]
    finally:
        view.close()
        plan.close()
        parent.close()
        for card in cards:
            card.close()
        TaskManager.reset()
