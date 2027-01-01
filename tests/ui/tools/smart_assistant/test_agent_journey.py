# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exercise the same selection and two review dimensions in one or two child jobs."""

import json
from pathlib import Path
from time import monotonic

import pytest

from tests.application.translation.test_terminology_run_snapshot import _ready, _Source
from tests.conftest import make_entry
from tests.smart_assistant.agents.test_agent_loop import Script, call
from tests.smart_assistant.agents.test_scoped_queries import _context
from tests.ui.tools.smart_assistant.test_request_lifecycle_panel import _requests, _until, environment as panel_fixture
from transbridge.application.assistant_agents.capabilities import QUERY_NAMES
from transbridge.application.local_logs import configure_logs, read_events, shutdown_logs
from transbridge.application.tasks import TaskRuntime
from transbridge.application.translation.ai_request_budget import AiRequestBudget
from transbridge.bootstrap.adapters import SystemClock, UuidGenerator
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.filesystem_paths import extended_path
from transbridge.smart_assistant.agents.agent_runtime import AgentRuntime
from transbridge.smart_assistant.context_budget import ContextBudget
from transbridge.smart_assistant.request_protocol import COVERAGE_TOOL, ROUTING_TOOL
from transbridge.smart_assistant.request_scope import capture_agent_scope
from transbridge.smart_assistant.skills.skill_loader import SkillLoader
from transbridge.smart_assistant.skills.skill_registry import SkillRegistry

environment = panel_fixture


@pytest.fixture
def local_details(tmp_path):
    root = tmp_path / "log"
    configure_logs(root)
    try:
        yield extended_path(root, force=True)
    finally:
        shutdown_logs()


@pytest.mark.parametrize("jobs", [1, 2])
def test_foreground_wakes_after_read_only_jobs_and_cites_their_results(environment, monkeypatch, jobs, local_details):
    service = environment.service
    row = make_entry("Topic:00000001|0~DIAL:FULL", "Sword", "甲", context="DIAL:FULL")
    collection = TranslationEntryCollection([row])
    scope = capture_agent_scope(_context(collection, [row]), terminology=_Source(_ready("old", "d1")))
    skills = SkillLoader.load_all(Path(__file__).resolve().parents[4] / "data" / "skills")
    monkeypatch.setattr(SkillRegistry, "_skills", {s.name: s for s in skills})
    grants = QUERY_NAMES
    paths = []

    def investigate(messages):
        goal = json.loads(messages[1]["content"])["goal"]
        if messages[-1]["role"] == "user":
            return call("query_scoped_entries", {})
        result = json.loads(messages[-1]["content"])
        if messages[-1]["name"] == "query_scoped_entries":
            return call("read_entries", {"entry_keys": [result["entries"][0]["entry_key"]]}, "read")
        if messages[-1]["name"] == "read_entries":
            if goal != "语气":
                return call("lookup_terminology", {"term": result["entries"][0]["original"]}, "term")
            return call("read_dialogue_context", {"entry_key": result["entries"][0]["entry_key"]}, "dialogue")
        paths.append(messages[-1]["name"])
        observations = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
        if jobs == 1 and messages[-1]["name"] == "lookup_terminology":
            return call("read_dialogue_context", {"entry_key": observations[1]["entries"][0]["entry_key"]}, "dialogue")
        ids = [e["evidence_id"] for obs in observations for e in obs["entries"] if "evidence_id" in e]
        return call(
            "finish_agent",
            {
                "findings": [{"reason": "核对结果", "evidence_ids": ids}],
                "gaps": [result["gap"]] if "gap" in result else [],
            },
            "finish",
        )

    service.agent_runtime = AgentRuntime(
        service,
        TaskRuntime(id_generator=UuidGenerator(), clock=SystemClock()),
        scope_for=lambda c, r: scope,
        grants_for=lambda c, r: grants,
        client_factory=lambda: Script(investigate),
        window=ContextBudget(output_reserve=200),
        outbound=AiRequestBudget(1),
        enabled=True,
    )
    original = environment.client.chat_stream_with_tools
    stages = []
    sizes = []

    def foreground(messages, tokens, tools, on_chunk, **kwargs):
        sizes.append(ContextBudget().measure(messages, tools).messages)
        names = {t.name for t in tools}
        if ROUTING_TOOL in names:
            return original(messages, tokens, tools, on_chunk, **kwargs)
        assert "delegate_agents" in names and "read_agent_result" in names
        assert "finish_agent" not in names and "read_entries" not in names
        state = next(
            json.loads(m["content"])["decision_context"]
            for m in reversed(messages)
            if '"kind":"request_decision_context"' in m.get("content", "")
        )
        if not stages:
            stages.append("delegate")
            tasks = [
                {"goal": goal, "item_ids": state["ready_item_ids"], "tools": list(grants), "skills": [skill]}
                for goal, skill in (("术语", "terminology_review"), ("语气", "dialogue_review"))
            ]
            if jobs == 1:
                tasks = [{"goal": "术语和语气", "item_ids": state["ready_item_ids"], "tools": sorted(grants)}]
            return call("delegate_agents", {"tasks": tasks}, "delegate")
        agents = state["agents"]
        expected = {"completed", "partial"} if jobs == 2 else {"partial"}
        assert len(agents) == jobs and {r["status"] for r in agents} == expected
        assert all(r["coverage"]["complete"] == r["coverage"]["total"] == 1 for r in agents)
        if stages == ["delegate"]:
            stages.append("page")
            return call(
                "read_agent_result",
                {"run_id": agents[0]["run_id"], "version": agents[0]["version"], "offset": 0, "limit": 2000},
                "page",
            )
        stages.append("answer")
        assert "甲" in str(messages)
        return call(
            COVERAGE_TOOL,
            {
                "answer": "选区内的术语已检查，缺少核对语气的关联台词。",
                "item_ids": ["answer"],
                "dispositions": {"answer": "answered"},
                "finding_refs": [{"run_id": r["run_id"], "version": r["version"], "index": 0} for r in agents],
            },
            "answer",
        )

    monkeypatch.setattr(environment.client, "chat_stream_with_tools", foreground)
    start = monotonic()
    environment.panel.chat.send_user_message("检查选中对话的术语和语气，先给报告")
    _until(
        lambda: bool(_requests(environment)) and _requests(environment)[0].terminal,
        timeout=12,
        diagnostic=lambda: (stages, _requests(environment), environment.panel.chat._conversation.get_transcript()[-2:]),
    )
    (request,) = _requests(environment)
    assert request.status == "completed" and not request.effects
    assert stages == ["delegate", "page", "answer"]
    assert row.translation == "甲"
    assert sorted(paths) == ["lookup_terminology", "read_dialogue_context"]
    usage = list(service.state(environment.binding.context)["agent_usage"].values())
    assert len(usage) == (8 if jobs == 2 else 5)
    assert all(row["retry_of"] is None and row["source"] == "estimated" for row in usage)
    shutdown_logs()
    (detail,) = (local_details / "assistant").rglob("events.jsonl")
    events = list(read_events(detail.parent))
    child_results = [row for row in events if row["kind"] == "agent_result"]
    assert len(child_results) == jobs
    assert {row["agent_run_id"] for row in child_results} == {row["run_id"] for row in usage}
    assert {row["request_id"] for row in child_results} == {request.request_id}
    assert any(row["kind"] == "conversation" and row["phase"] == "reply" for row in events)
    assert events[-1]["kind"] == "request_finished" and events[-1]["status"] == "completed"
    print({
        "jobs": jobs,
        "peak_main_input_estimate": max(sizes),
        "seconds": round(monotonic() - start, 3),
        "child_reserved_input": sum(row["reserved_input"] for row in usage),
        "child_reserved_output": sum(row["reserved_output"] for row in usage),
    })
