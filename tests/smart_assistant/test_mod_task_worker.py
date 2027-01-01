# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""The desktop ReAct bridge waits off Qt for mod tasks, including confirmed reads."""

from threading import Event, get_ident
from types import SimpleNamespace
from unittest.mock import Mock

from PyQt6.QtCore import QObject, QTimer
import pytest

from tests.ui.tools.smart_assistant.test_request_lifecycle_panel import _until
from transbridge.smart_assistant.guardrails import InputValidationGuard, PermissionGuard
from transbridge.smart_assistant.session_controller import SessionController
from transbridge.smart_assistant.tool_execution_handler import ToolExecutionHandler
from transbridge.smart_assistant.tools import register_all
from transbridge.ui.tools.smart_assistant.react_execution_binding import ReactExecutionBinding


@pytest.mark.parametrize("tool", ["nexus_check", "fomod_analyze", "nexus_publish"])
@pytest.mark.parametrize("abort", [False, True])
def test_mod_task_waits_for_terminal_result_off_qt(tmp_path, tool, abort):
    register_all()
    archive = tmp_path / "input.zip"
    archive.touch()
    args = {
        "nexus_check": {},
        "fomod_analyze": {"new_archive": str(archive)},
        "nexus_publish": {"preview_task_id": "preview", "confirmed": True},
    }[tool]
    step = {"tool": tool, "args": args, "tool_call_id": "call"}
    main = get_ident()
    polling, release, cancelled = Event(), Event(), Event()
    calls, cards, delivered = [], [], []
    running = {"id": "job", "action": tool.replace("_", "."), "status": "running", "result": None, "error": None}

    def submit(ctx, action, params):
        calls.append((get_ident(), action, params))
        return running

    def follow(ctx, task_id, *, cancel=False):
        calls.append((get_ident(), task_id, cancel))
        if cancel:
            cancelled.set()
            return {**running, "status": "cancelled"}
        polling.set()
        assert release.wait(4), "Qt could not respond while the worker was polling"
        if abort and len(calls) == 2:
            return running
        result = {"status": "done", "published": True} if tool == "nexus_publish" else {"count": 1}
        return {**running, "status": "completed", "result": result}

    app = SimpleNamespace(mod_tasks=SimpleNamespace(assistant=submit, follow=follow))
    handler = ToolExecutionHandler(
        app,
        Mock(),
        on_tool_result=lambda source, result: delivered.append((get_ident(), source, result)),
        on_confirm_permission=lambda *_: pytest.fail("A confirmed operation should not ask again"),
    )
    handler._middlewares = [InputValidationGuard(), PermissionGuard()]
    parent = QObject()
    binding = ReactExecutionBinding(
        parent=parent, handler=handler, controller=lambda: controller, system_message=Mock()
    )
    controller = SessionController(
        tool_handler=handler, on_execute_react_async=binding.execute, on_present_tool_card=cards.append
    )
    controller.auto_mode = True
    try:
        controller.handle_user_message("执行")
        controller.handle_llm_response({"mode": "react", "steps": [step]})
        if tool == "nexus_check":
            assert not cards
        else:
            assert cards == [step] and not calls
            assert controller.handle_user_confirmed([step], confirmation_id=controller.pending_confirmation_id)
        _until(polling.is_set, diagnostic=lambda: (calls, delivered))
        assert controller.state is controller.State.EXECUTING and not delivered
        if abort:
            binding.abort()
        QTimer.singleShot(0, release.set)
        _until(lambda: cancelled.is_set() if abort else bool(delivered), diagnostic=lambda: (calls, delivered))
        worker = calls[0][0]
        assert worker != main
        assert calls == [(worker, running["action"], args), (worker, "job", False)] + (
            [(worker, "job", True)] if abort else []
        )
        if abort:
            assert not delivered
        else:
            ((thread, source, result),) = delivered
            assert thread == main and source is step
            assert result.success and result.data["status"] == "completed"
            assert controller.state is controller.State.THINKING
    finally:
        release.set()
        binding.close()
