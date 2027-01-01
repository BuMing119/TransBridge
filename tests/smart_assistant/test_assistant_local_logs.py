"""Reconstruct foreground, delegated and denied operations using only retained files."""

from dataclasses import replace
import json
from types import SimpleNamespace

import pytest

from tests.application.assistant_requests.test_routing_results import _setup
from tests.smart_assistant.agents.test_agent_loop import Script, invoke, respond, sample
from transbridge.application.assistant_requests.journal import EventCause
from transbridge.application.assistant_requests.models import ModelBinding
from transbridge.application.assistant_requests.routing_results import run_routing_call
from transbridge.application.assistant_requests.scheduler import TurnAdmission
from transbridge.application.assistant_requests.service import RequestService
from transbridge.application.contracts import RequestContext
from transbridge.application.security import SecretRedactor, SecretValue
from transbridge.filesystem_paths import extended_path
from transbridge.infra.llm_tool_calling import LlmTurn
from transbridge.smart_assistant.chat_worker import ChatWorker
from transbridge.smart_assistant.step_execution import reject_step
from transbridge.smart_assistant.tools.base import ToolResult, execute_with_guardrails

pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]


@pytest.fixture
def logs(tmp_path):
    from transbridge.application.local_logs import configure_logs, shutdown_logs

    configure_logs(tmp_path)
    service = RequestService(None)
    try:
        yield service
    finally:
        service.close()
        shutdown_logs()


def _read(tmp_path):
    from transbridge.application.local_logs import read_events, shutdown_logs

    shutdown_logs()
    root = extended_path(tmp_path / "assistant", force=True)
    return [list(read_events(path.parent)) for path in root.rglob("events.jsonl")]


def test_secret_schema_preserves_business_keys_and_undeclared_attempts():
    from transbridge.application.security.tool_arguments import has_secret_fields, project_arguments

    schema = {"properties": {"rows": {"items": {"properties": {"credential": {"writeOnly": True}}}}}}
    data = {"rows": [{"credential": "private", "password": "swordfish", "token": SecretValue("private")}]}
    assert has_secret_fields(schema)
    projected = project_arguments(data, schema)
    assert projected["rows"] == [
        {"credential": SecretRedactor.REDACTED, "password": "swordfish", "token": SecretRedactor.REDACTED}
    ]
    assert data["rows"][0]["credential"] == "private"


def _binding(service, request_id="r", stage="execution"):
    context = RequestContext("owner", session_id="session")
    admission = TurnAdmission("session", request_id, 1, (), "view", "turn", 1, 0, stage)
    return SimpleNamespace(
        service=service, context=context, admission=admission, batch=SimpleNamespace(batch_id="batch")
    )


def test_routing_main_and_delegation_share_one_group_without_hidden_content(logs, tmp_path):
    from transbridge.application.local_logs import current_group
    from transbridge.smart_assistant.turn_logging import for_binding

    class Client:
        def __init__(self):
            self._api_key = "private-api-echo"

        def chat_stream_with_tools(self, messages, limit, tools, callback):
            current_group().event("fake_send", body=messages)
            return LlmTurn(text="答复", stop_reason="stop", provider_content=({"thinking": "hidden-private"},))

    routing = _binding(logs, "", "routing")
    trace = for_binding(routing)
    history = [
        {"role": "user", "content": "password: swordfish", "message_id": "input"},
        {"role": "assistant", "content": "前文", "provider_content": [{"thinking": "hidden-private"}]},
    ]
    trace.conversation(history)
    applied = {
        "batch": {"batch_id": "batch", "receipts": [{"request_id": "r", "status": "applied"}]},
        "status": "applied",
    }
    logs.local_history.committed(routing.context, {"batches": [applied]}, ())
    binding = _binding(logs)
    binding.admission = replace(
        binding.admission, model_binding=ModelBinding("local", 4, "所选预设", "never-include-account-id")
    )
    worker = ChatWorker(Client(), [{"role": "user", "content": "压缩后"}], tools=[])
    worker.trace = for_binding(binding)
    worker.start()
    worker.join(5)
    assert not worker.is_alive()
    worker.trace.conversation([{"role": "assistant", "content": "答复 private-api-echo"}], phase="reply")
    run, reader = sample()
    with logs.local_history.delegation(binding.context, run).bind():
        assert invoke(run, reader, Script(respond)).status == "completed"
    logs.local_history.committed(binding.context, {"requests": [{"request_id": "r", "status": "completed"}]}, ())
    (events,) = _read(tmp_path)
    assert "hidden-private" not in str(events)
    assert "private-api-echo" not in str(events)
    assert "password: swordfish" in str(events)
    send = next(row for row in events if row["kind"] == "fake_send")
    assert send["body"][0]["content"] == "压缩后" and send["turn_id"] == "turn"
    assert send["request_id"] == "r" and send["actor"] == "main"
    assert send["preset_name"] == "所选预设" and send["preset_revision"] == 4
    assert "never-include-account-id" not in str(events)
    queries = [row for row in events if row["kind"] == "tool_result" and row["actor"] == "agent"]
    assert [row["tool"] for row in queries] == ["query_scoped_entries", "read_entries"]
    assert all(row["executed"] and row["agent_run_id"] == run.run_id for row in queries)


def test_denial_and_actual_failure_are_distinct(logs, tmp_path):
    binding = _binding(logs)
    gate = SimpleNamespace(
        service=logs,
        context=binding.context,
        admission=binding.admission,
        begin_step=lambda *_a, **_kw: None,
        before=lambda *_: SimpleNamespace(effect_id=""),
        after=lambda *_: None,
    )
    context = SimpleNamespace(assistant_gate=gate)
    step = {"tool": "read", "args": {"password": "swordfish"}, "tool_call_id": "denied"}
    reject_step(step, context, ToolResult.fail("用户拒绝", error_code="CONFIRMATION_DENIED"))
    spec = SimpleNamespace(
        name="read",
        parameters={"properties": {"key": {"writeOnly": True}}},
        execute=lambda args, _: ToolResult.fail("找不到词条" + args["key"], data={"key": "token"}),
    )
    execute_with_guardrails(spec, {"key": "private-code", "password": "swordfish"}, context, [])
    logs.close()
    (events,) = _read(tmp_path)
    assert "private-code" not in str(events)
    denied, failed = [row for row in events if row["kind"] == "tool_result"]
    assert not denied["executed"] and denied["tool_call_id"] == "denied"
    assert failed["executed"] and not failed["result"]["success"]
    assert failed["arguments"]["password"] == "swordfish" and failed["result"]["data"]["key"] == "token"


def test_tool_exception_keeps_effect_identity_and_masks_credential_echo(logs, tmp_path):
    binding = _binding(logs)
    gate = SimpleNamespace(
        service=logs,
        context=binding.context,
        admission=binding.admission,
        dispatch_id="d",
        begin_step=lambda *_a, **_kw: SimpleNamespace(step_id="s"),
        attempt=lambda *_: 2,
        attempt_finished=lambda *_: None,
        finish_step=lambda *_: None,
        before=lambda *_: SimpleNamespace(effect_id="write"),
        failed=lambda *_: None,
    )

    def fail(args, context):
        raise OSError("写入后出错 " + args["secret_input"])

    spec = SimpleNamespace(name="edit", parameters={"properties": {"secret_input": {"writeOnly": True}}}, execute=fail)
    with pytest.raises(OSError, match="写入后出错"):
        execute_with_guardrails(spec, {"secret_input": "private-code"}, SimpleNamespace(assistant_gate=gate), [])
    logs.close()
    (events,) = _read(tmp_path)
    assert "private-code" not in str(events)
    (result,) = [row for row in events if row["kind"] == "tool_result"]
    assert result["executed"] and result["effect_id"] == "write"
    assert (result["dispatch_id"], result["step_id"], result["attempt_number"]) == ("d", "s", 2)
    assert result["result"]["error_code"] == "OSError"


def test_direct_reply_is_logged_after_routing_commit_only(logs, composed, tmp_path):
    service, context, admission, batch, parsed, parent = _setup(composed)
    trace = service.local_history.turn(context, admission, batch)
    trace.conversation([{"role": "user", "content": "question", "message_id": "input"}])
    parsed["arguments"]["directives"] = [
        {"local_id": "reply", "message_id": "input", "span": [0, 8], "action": "RESPOND", "response": "answer"}
    ]
    receipt = run_routing_call(service, context, admission, batch.batch_id, parsed, parent, cancelled=lambda: False)
    assert not receipt["is_error"]
    assert not trace.group.enabled
    (events,) = _read(tmp_path)
    committed = next(row for row in events if row.get("phase") == "committed")
    assert committed["messages"][-1]["content"] == "answer"
    assert committed["messages"][0]["tool_call_id"] == "routing"


def test_ignored_confirmation_and_closed_group_cannot_mix_sessions(logs, tmp_path):
    first = _binding(logs)
    trace = logs.local_history.turn(first.context, first.admission)
    trace.conversation([{"role": "user", "content": "first-only"}])
    reason = EventCause("confirmation.ignored", "user", {"request_ids": ["r"], "turn_id": "turn"})
    logs.local_history.committed(first.context, {}, (), reason)
    logs.local_history.committed(first.context, {"requests": [{"request_id": "r", "status": "cancelled"}]}, ())
    trace.event("late", text="late-secret")
    second = RequestContext("other", session_id="session")
    logs.local_history.turn(second, first.admission).conversation([{"role": "user", "content": "second-only"}])
    logs.close()
    events = _read(tmp_path)
    assert len(events) == 2 and "late-secret" not in str(events)
    own = next(group for group in events if "first-only" in str(group))
    assert "second-only" not in str(own)
    ignored = next(row for row in own if row["kind"] == "confirmation")
    assert not ignored["executed"] and ignored["decision"] == "confirmation.ignored"
    assert own[-1]["status"] == "cancelled"
    summaries = [json.loads(path.read_text(encoding="utf-8")) for path in (tmp_path / "assistant").rglob("summary.log")]
    assert {row["owner"] for row in summaries} == {"owner", "other"}


def test_identical_visible_and_sent_message_has_one_local_material(logs, tmp_path):
    binding = _binding(logs)
    trace = logs.local_history.turn(binding.context, binding.admission)
    message = {"role": "user", "content": "unchanged-game-token"}
    for index in range(10):
        trace.conversation([{**message, "message_id": "input"}])
        trace.group.request(str(index), {"messages": [message]})
    logs.close()
    (events,) = _read(tmp_path)
    assert sum(row["kind"] == "request" for row in events) == 10
    assert all(row["message_ids"] == ["input"] for row in events if row["kind"] == "conversation")
    file = next(extended_path(tmp_path / "assistant", force=True).rglob("events.jsonl"))
    assert file.read_text(encoding="utf-8").count("unchanged-game-token") == 1
