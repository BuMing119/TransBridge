"""Use real native jobs to exercise coalescing, controls and stale Qt deliveries."""

from dataclasses import replace
from datetime import UTC, datetime
import sys
from threading import Event, get_ident
from time import monotonic
import traceback
from types import SimpleNamespace
from uuid import uuid4

from PyQt6 import sip
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget
import pytest

from transbridge.application.assistant_requests.models import (
    AssistantExecutionRef,
    Delegation,
    ExecutionDispatch,
    RequestItem,
    UserRequest,
)
from transbridge.application.assistant_requests.service import RequestService
from transbridge.application.contracts import RequestContext
from transbridge.application.tasks import JobState, TaskRuntime
from transbridge.application.tasks.projection import RuntimeTaskProjection
from transbridge.smart_assistant.agents.agent_task_runtime import AgentTaskRuntime
from transbridge.ui.tools.smart_assistant import agent_binding
from transbridge.ui.tools.smart_assistant.agent_progress_view import AgentProgressView
from transbridge.ui.tools.smart_assistant.request_list_view import RequestListView
from transbridge.ui.tools.smart_assistant.request_progress_view import RequestProgressPresenter
from transbridge.ui.tools.smart_assistant.theme_support import SmartAssistantTheme

_APP = QApplication.instance() or QApplication([])


def _until(predicate):
    deadline = monotonic() + 4
    while not predicate() and monotonic() < deadline:
        _APP.processEvents()
        QTest.qWait(8)
    assert predicate()


@pytest.fixture
def case(monkeypatch):
    callback_errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *args: callback_errors.append(traceback.format_exception(*args)))
    runtime = TaskRuntime(
        id_generator=SimpleNamespace(new_id=lambda: uuid4().hex),
        clock=SimpleNamespace(now=lambda: datetime.now(UTC)),
    )
    context = RequestContext("owner", session_id="s")
    tasks = AgentTaskRuntime(runtime, context)
    handles = [tasks.reserve("r", 1, name, "Review") for name in ("left", "right")]
    dispatches = []
    for handle, name in zip(handles, ("left", "right"), strict=True):
        runtime.start(handle.ref, handle.owner)
        execution = AssistantExecutionRef("r", 1, ("i",), "attempt", name, "turn", "s")
        grant = Delegation("batch", 0, "scope", name, ("read_entries",), ("terminology",))
        dispatches.append(ExecutionDispatch(name, execution, handle.job_id, handle.run_id, delegation=grant))
    request = UserRequest("r", "s", "Review", (RequestItem("i", "test"),), dispatches=tuple(dispatches))
    state = {
        "requests": [request.to_dict()],
        "agent_usage": {
            "attempt": {
                "request_id": "r",
                "revision": 1,
                "dispatch_id": "left",
                "run_id": handles[0].run_id,
                "status": "settled",
                "charged_tokens": 30,
                "duration_ms": 1500,
                "model": "model-A",
                "source": "estimated",
            }
        },
    }
    reads = []
    active = Event()
    active.set()

    def read(_context):
        reads.append(get_ident())
        return state

    view = AgentProgressView()
    projection = RuntimeTaskProjection(runtime)
    binding = agent_binding.AgentBinding(
        view,
        service=SimpleNamespace(state=read, requests=RequestService.requests),
        context=context,
        request=request,
        runtime=runtime,
        projection=projection,
        current=active.is_set,
    )
    view.show()
    try:
        _until(lambda: len(view.rows) == 2)
        yield SimpleNamespace(
            view=view,
            binding=binding,
            state=state,
            request=request,
            runtime=runtime,
            context=context,
            left=handles[0],
            right=handles[1],
            reads=reads,
            active=active,
        )
    finally:
        binding.close()
        binding.close()
        for handle in handles:
            snapshot = runtime.get(handle.ref, handle.owner)
            if not snapshot.is_terminal:
                if snapshot.state != JobState.CANCELLING:
                    runtime.cancel(handle.ref, handle.owner)
                runtime.finish_cancelled(handle.ref, handle.owner)
        runtime.close()
        assert not callback_errors


def test_coalesced_progress_and_exact_runtime_controls(case):
    left = case.left
    row = case.view.rows[left.run_id]
    assert "model-A" in row.summary.text() and "30 Token" in row.summary.text()
    assert "估算" in row.summary.text() and "1.5 秒" in row.summary.text()
    assert "terminology" in row.summary.text() and "读取原译文" in row.summary.text()
    assert "Token" not in case.view.rows[case.right.run_id].summary.text()
    for index in range(500):
        latest = case.runtime.update_progress(
            left.ref, left.owner, {"rounds": index, "queries": 2, "complete": 3, "partial": 4, "unread": 1, "total": 8}
        )
    _until(lambda: row.data.revision == latest.revision)
    assert len(case.reads) < 10
    assert "完整读取 3 条" in row.summary.text() and "499 轮" in row.summary.text()
    assert get_ident() not in case.reads
    row.buttons["pause"].click()
    _until(lambda: "resume" in row.data.actions)
    assert case.runtime.get(left.ref, left.owner).state == JobState.PAUSED
    row.buttons["cancel"].click()
    _until(lambda: "正在停止" in row.summary.text())
    assert case.runtime.get(case.right.ref, case.right.owner).state == JobState.RUNNING
    case.view.close()


def _completed(case):
    left, right = case.request.dispatches
    completed = replace(
        left, status="partial", last_sequence=7, delegation=replace(left.delegation, result_ref="secret")
    )
    case.state.update(
        requests=[replace(case.request, dispatches=(right, completed)).to_dict()],
        agent_results={
            left.run_id: {
                "count": 1,
                "coverage": {"total": 3, "complete": 1, "partial": 1, "unread": 1},
                "gaps": ["未读完"],
            }
        },
    )
    case.binding.refresh()
    row = case.view.rows[left.run_id]
    _until(lambda: "read" in row.data.actions)
    assert "完整读取 1 条" in row.summary.text() and "未读完" in row.summary.text()
    assert "secret" not in row.summary.text()
    return row


def test_continue_instruction_is_only_shown_for_enabled_results(case):
    case.binding._service.agent_runtime = SimpleNamespace(enabled=True, messaging_enabled=True)
    case.binding.refresh()
    active = case.view.rows[case.left.run_id]
    _until(lambda: not active.command.isHidden())
    assert active.command.text().endswith(f"补充调查 {active.data.run_id}")
    case.binding._service.agent_runtime.messaging_enabled = False
    row = _completed(case)
    assert row.command.isHidden() and not row.command.text()
    case.binding._service.agent_runtime = SimpleNamespace(enabled=True, resume_enabled=True)
    case.binding.refresh()
    _until(lambda: not row.command.isHidden())
    assert row.command.text().endswith(f"继续调查 {row.data.run_id}") and "费用" in row.command.text()
    case.binding._service.agent_runtime.resume_enabled = False
    case.binding.refresh()
    _until(row.command.isHidden)
    assert not row.command.text()


def test_each_page_rechecks_authorization_and_unavailable_content_is_cleared(case, monkeypatch):
    calls = []

    def verify(_service, _context, request_id, run_id, version):
        calls.append((request_id, run_id, version, get_ident()))
        if len(calls) > 1:
            raise PermissionError("revoked")
        return {"findings": [{"reason": "词条不一致", "evidence": [{"original": "B" * 8001}]}]}

    monkeypatch.setattr(agent_binding, "verified_material", verify)
    row = _completed(case)
    row.buttons["read"].click()
    _until(case.view.material.isVisible)
    assert "词条不一致" in case.view.material.toPlainText()
    assert calls[0][:3] == ("r", case.left.run_id, 7)
    assert calls[0][-1] != get_ident()
    case.view.next.click()
    _until(lambda: "无法核验" in case.view.status.text())
    assert len(calls) == 2
    assert not case.view.material.toPlainText()
    case.view.close()


def test_switch_session_during_read_closes_subscription_and_ignores_late_completion(case, monkeypatch):
    started, release, completed = Event(), Event(), Event()

    def read(*_args):
        started.set()
        try:
            assert release.wait(5)
            return {"findings": [{"reason": "stale", "evidence": []}]}
        finally:
            completed.set()

    monkeypatch.setattr(agent_binding, "verified_material", read)
    row = _completed(case)
    try:
        row.buttons["read"].click()
        _until(started.is_set)
        case.active.clear()
        _until(lambda: case.binding._subscription.closed)
        assert not completed.is_set()
    finally:
        release.set()
    _until(completed.is_set)


def test_destroyed_without_finished_releases_background_subscription(case):
    subscription = case.binding._subscription
    sip.delete(case.view)
    assert subscription.closed


def test_request_list_and_card_open_same_investigation_and_release_on_switch(case, monkeypatch):
    task_manager = SimpleNamespace(runtime=case.runtime, task_projection=RuntimeTaskProjection(case.runtime))
    monkeypatch.setattr("transbridge.smart_assistant.tools.task_manager.TaskManager", lambda: task_manager)
    facade = QWidget()
    view = RequestListView(facade)
    binding = SimpleNamespace(
        service=SimpleNamespace(state=lambda context: case.state, requests=RequestService.requests),
        facade=facade,
        context=case.context,
        inputs=SimpleNamespace(generation=1),
        active=True,
        closed=False,
        session_loading=SimpleNamespace(preview=False),
        control=None,
        management=SimpleNamespace(show_timeline=None),
        view=view,
    )
    messages = SimpleNamespace(attach=lambda *args: None, detach=lambda *args: None)
    presenter = RequestProgressPresenter(binding, messages, SmartAssistantTheme())
    try:
        view.display((case.request,))
        view.agent_button.click()
        first = presenter._investigation
        _until(lambda: len(first.view.rows) == 2)
        presenter.cards["r"].investigations.click()
        second = presenter._investigation
        assert first._subscription.closed
        _until(lambda: len(second.view.rows) == 2)
        view.display(())
        assert second._subscription.closed and presenter._investigation is None
    finally:
        presenter.close()
        presenter.close()
        facade.close()
        case.view.close()
