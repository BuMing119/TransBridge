"""Use native runtime projections and request-scoped review for delegated work."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import get_ident
from types import SimpleNamespace
from uuid import uuid4

import pytest

from tests.application.assistant_requests.test_agent_findings import seed_findings
from transbridge.application.assistant_requests.models import (
    AssistantExecutionRef,
    Delegation,
    ExecutionDispatch,
    RequestItem,
    UserRequest,
)
from transbridge.application.contracts import RequestContext
from transbridge.application.io.identity import EntryKey, SourceNamespace
from transbridge.application.tasks import TaskRuntime
from transbridge.smart_assistant.agents.agent_task_runtime import AgentTaskRuntime
from transbridge.ui.tools.smart_assistant import check_evidence
from transbridge.ui.tools.smart_assistant.check_progress import check_summary, saved_checks

pytest_plugins = ["tests.ui.tools.smart_assistant.test_agent_result_review"]


def test_native_task_projection_only_uses_exact_run_without_extra_subscription():
    runtime = TaskRuntime(
        id_generator=SimpleNamespace(new_id=lambda: uuid4().hex),
        clock=SimpleNamespace(now=lambda: datetime.now(UTC)),
    )
    context = RequestContext("owner", session_id="s")
    tasks = AgentTaskRuntime(runtime, context)
    handles = [tasks.reserve("r", 1, name, "Review") for name in ("left", "right")]
    dispatches = []
    try:
        for handle, name in zip(handles, ("left", "right"), strict=True):
            runtime.start(handle.ref, handle.owner)
            execution = AssistantExecutionRef("r", 1, ("i",), "attempt", name, "turn", "s")
            grant = Delegation("batch", 0, "scope", name, ("read_entries",))
            dispatches.append(ExecutionDispatch(name, execution, handle.job_id, handle.run_id, delegation=grant))
        request = UserRequest("r", "s", "Review", (RequestItem("i", "test"),), dispatches=tuple(dispatches))
        service = SimpleNamespace(agent_runtime=SimpleNamespace(tasks=runtime))
        runtime.pause(handles[0].ref, handles[0].owner)
        runtime.update_progress(handles[1].ref, handles[1].owner, {"rounds": 500, "queries": 10, "total": 120})
        rows = saved_checks((request,), {}, service=service, context=context)
        assert check_summary(request, rows) == "正在检查right\nleft · 已暂停"
        assert check_summary(request, saved_checks((request,), {})) == "正在检查left和right"
    finally:
        for handle in handles:
            runtime.cancel(handle.ref, handle.owner)
            runtime.finish_cancelled(handle.ref, handle.owner)
        runtime.close()


def test_each_page_rechecks_authorization_and_clears_unavailable_content(composed, review_case, monkeypatch):
    seed_findings(composed)
    view = review_case.view()
    dialog = review_case.review.dialog
    calls = []
    key = EntryKey(SourceNamespace.legacy(), "INFO:123", "None").serialize()

    def verify(_service, _context, request_id, run_id, version):
        calls.append((request_id, run_id, version, get_ident()))
        if len(calls) > 1:
            raise PermissionError("revoked")
        evidence = {"entry_key": key, "original": "<b>line</b>\n\n" + "B" * 8001, "context": None}
        return {"findings": [{"reason": "词条不一致", "evidence": [evidence]}]}

    monkeypatch.setattr(check_evidence, "verified_material", verify)
    assert not calls
    dialog.tabs.setCurrentWidget(dialog.evidence)
    work, received, _ = review_case.pending.pop()
    with ThreadPoolExecutor(1) as pool:
        received(pool.submit(work).result())
    evidence = dialog.evidence
    text = evidence.material.toPlainText()
    assert evidence.material.isReadOnly() and "INFO:123" in text and "<b>line</b>\n\n" in text
    assert "legacy:v1" not in text and "None" not in text and "语境" not in text
    assert calls[0][:3] == ("r", "run-0", 4)
    assert calls[0][-1] != get_ident()
    assert not evidence.previous.isEnabled()
    evidence.next.click()
    assert not evidence.material.toPlainText()
    work, _, options = review_case.pending.pop()
    with pytest.raises(PermissionError) as err:
        work()
    options["failed"](err.value)
    assert "无法读取" in evidence.title.text()
    assert len(calls) == 2 and not evidence.material.toPlainText()
    assert not view.detail.toPlainText() and not view.model.rows


def test_late_page_cannot_land_in_another_session(composed, review_case):
    seed_findings(composed)
    review_case.view()
    dialog = review_case.review.dialog
    dialog.tabs.setCurrentWidget(dialog.evidence)
    work, received, _ = review_case.pending.pop()
    page = work()
    review_case.binding._turn_generation += 1
    received(page)
    assert review_case.review.dialog is None
