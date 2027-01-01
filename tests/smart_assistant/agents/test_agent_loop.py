# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Scripted native calls against real scoped queries, without Qt or an API."""

from dataclasses import replace
import json

import pytest

from tests.conftest import make_entry
from transbridge.application.assistant_agents.budget import AgentLimits
from transbridge.application.assistant_agents.models import AgentRun, AgentTask
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.infra.llm_tool_calling import LlmToolCall, LlmTurn
from transbridge.infra.llm_usage import UsageAttempt
from transbridge.smart_assistant.agents.agent_loop import investigate
from transbridge.smart_assistant.context_budget import ContextBudget
from transbridge.smart_assistant.tools.entry_queries import ScopedQueries


class Script:
    def __init__(self, respond, *, model="fake"):
        self.respond = respond
        self.sent = []
        self.model = model

    def chat_stream_with_tools(self, messages, limit, tools, callback, *, send_permit, usage_callback, purpose):
        attempt = UsageAttempt("openai", self.model, purpose, usage_callback)
        with send_permit(attempt):
            self.sent.append((messages, limit, tools))
            result = self.respond(messages)
        return replace(result, usage=attempt.finish())


def sample(text="A", run_id="run"):
    entry = make_entry(original=text, translation="甲")
    scope = AgentScope(
        source_id="src", version="v1", keys=(entry.identity,), read_batch=lambda keys: [entry], current=lambda: True
    )
    reader = ScopedQueries(scope, request_id="r", revision=1, dispatch_id="d", run_id=run_id)
    task = AgentTask("review " + run_id, ("i",), ("query_scoped_entries", "read_entries"))
    return AgentRun("r", 1, "d", run_id, task, frozenset(task.tools)), reader


def call(name, arguments, identity="first"):
    return LlmTurn(tool_calls=(LlmToolCall(identity, name, arguments),), stop_reason="tool_calls")


def respond(messages):
    if messages[-1]["role"] == "user":
        return call("query_scoped_entries", {"search_query": "A"})
    rows = json.loads(messages[-1]["content"])["entries"]
    if not rows:
        return call("finish_agent", {"findings": [], "gaps": ["无匹配"]}, "empty")
    row = rows[0]
    if "evidence_id" not in row:
        return call("read_entries", {"entry_keys": [row["entry_key"]]}, "second")
    finding = {"reason": "核实", "evidence_ids": [row["evidence_id"]]}
    return call("finish_agent", {"findings": [finding], "gaps": []}, "finish")


def invoke(run, reader, client, **kwargs):
    kwargs.setdefault("permission", lambda run: run.capabilities)
    kwargs.setdefault("window", ContextBudget())
    return investigate(run, client_factory=lambda: client, reader=reader, definitions=reader.definitions, **kwargs)


def test_different_results_choose_different_follow_ups_and_keep_private_history():
    first = Script(respond)
    second = Script(respond)
    result = invoke(*sample(run_id="private"), first)
    assert result.status == "completed", result
    assert result.coverage["complete"] == 1
    assert result.findings[0]["evidence"][0]["run_id"] == "private"
    assert len(first.sent) == 3
    assert invoke(*sample("B"), second).status == "failed"
    assert len(second.sent) == 2 and "private" not in str(second.sent)
    assert all(limit > 0 for _, limit, _ in first.sent)


def test_invalid_finding_does_not_discard_independent_verified_material():
    def mixed(messages):
        turn = respond(messages)
        finish = turn.tool_calls[0]
        if finish.name == "finish_agent":
            finish.arguments["findings"].append({"reason": "fabricated", "evidence_ids": ["unknown"]})
        return turn

    result = invoke(*sample(), Script(mixed))
    assert result.status == "partial" and result.gaps
    assert [finding["reason"] for finding in result.findings] == ["核实"]


def test_last_query_is_not_delivery_if_next_turn_cannot_run():
    run, reader = sample()
    client = Script(respond)
    result = invoke(run, reader, client, limits=AgentLimits(rounds=2))
    assert result.status == "failed" and len(client.sent) == 2
    assert result.failure == "limit" and "用量上限" in result.gaps[0]
    assert reader.coverage()["complete"] == 0


@pytest.mark.parametrize("reason", ["cancelled", "length", "max_tokens", "error"])
def test_cutoff_cannot_execute_query(reason):
    client = Script(lambda messages: replace(respond(messages), stop_reason=reason))
    assert invoke(*sample(), client).status == "failed"
    assert len(client.sent) == 1


def test_revoke_or_exhaust_before_first_send():
    client = Script(respond)
    assert invoke(*sample(), client, permission=lambda run: frozenset()).status == "failed"
    assert invoke(*sample(), client, limits=AgentLimits(tokens=1)).status == "failed"
    assert invoke(*sample(), client, cancelled=lambda: True).status == "cancelled"
    assert not client.sent


def test_failure_reason_survives_without_exposing_provider_errors_to_results():
    def fail(_messages):
        raise TimeoutError("run-id secret diagnostic")

    result = invoke(*sample(), Script(fail))
    assert result.failure == "network" and result.gaps == ("网络连接中断，检查未完成。",)
    assert "secret" not in str(result)


def test_no_compatibility_retry_when_permission_changes():
    class Retry(Script):
        def chat_stream_with_tools(self, messages, limit, tools, callback, *, send_permit, usage_callback, purpose):
            for _ in range(2):
                with send_permit(UsageAttempt("openai", "fake", purpose)):
                    self.sent.append(messages)
            pytest.fail("second request sent")

    client = Retry(respond)
    assert (
        invoke(*sample(), client, permission=lambda r: frozenset() if client.sent else r.capabilities).status
        == "failed"
    )
    assert len(client.sent) == 1


def test_unbounded_queries_and_fabricated_finish_are_stopped():
    client = Script(lambda messages: call("query_scoped_entries", {}, str(len(messages))))
    result = invoke(*sample(), client, limits=AgentLimits(queries=2))
    assert result.status == "failed" and len(client.sent) == 3
    bad = Script(lambda _: call("finish_agent", {"findings": [{"reason": "x", "evidence_ids": ["fake"]}], "gaps": []}))
    assert invoke(*sample(), bad).status == "failed"


def test_legacy_client_cannot_be_used_for_investigation():
    class Legacy:
        def chat_stream_with_tools(self, *args, **kwargs):
            pytest.fail("uncontrolled send")

    assert invoke(*sample(), Legacy()).status == "failed"
