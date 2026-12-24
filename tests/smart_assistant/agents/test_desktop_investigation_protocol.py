# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exercise the actual foreground context rebuild and native investigation menu."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.application.assistant_context.test_history_queries import _request
from transbridge.application.assistant_agents.capabilities import (
    AGENT_CONTROLS,
    CANCEL_AGENT,
    DELEGATE,
    QUERY_NAMES,
    READ_AGENT,
    RESUME_AGENT,
    SEND_MESSAGE,
)
from transbridge.application.assistant_context.models import PreparationWait
from transbridge.application.assistant_requests.agent_usage import PARENT_TOKEN_LIMIT
from transbridge.config.llm import LLMConfig
from transbridge.smart_assistant.context_budget import ContextBudget
from transbridge.smart_assistant.context_runtime import ContextRuntime
from transbridge.smart_assistant.native_tools import build_native_tool_definitions
from transbridge.smart_assistant.request_model_input import RequestModelInput
from transbridge.smart_assistant.skills.skill_loader import SkillLoader
from transbridge.smart_assistant.skills.skill_registry import SkillRegistry

pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]


def _queries(tools):
    schema = next(tool.input_schema for tool in tools if tool.name == DELEGATE)
    return schema["properties"]["tasks"]["items"]["properties"]["tools"]["items"]["enum"]


def _prepare(composed, grants_for):
    _, service, context = composed
    _request(service, context)
    (request,) = service.requests(service.state(context))
    agents = SimpleNamespace(
        enabled=True,
        messaging_enabled=True,
        resume_enabled=True,
        grants_for=grants_for,
        templates=SimpleNamespace(catalog=lambda: ({"name": "dialogue"},)),
        models=SimpleNamespace(catalog=lambda: ("review",), api_key="private-provider-value"),
    )
    service.agent_runtime = agents
    tools = build_native_tool_definitions(request_stage="execution", delegation=True, agent_runtime=agents)
    service.scheduler.activate(context.session_id, "desktop")
    admission = service.scheduler.select_next_turn(
        context.session_id, "desktop", (request,), allowed_tools=tuple(t.name for t in tools)
    ).admission
    runtime = ContextRuntime(service, context, admission, client=object(), config=LLMConfig())
    detached = RequestModelInput(
        (),
        tools,
        ContextBudget(),
        request=request,
        request_state={"workspace_snapshot": "current view", "investigation_services": ["stale"]},
    )
    return runtime, detached


def test_authorized_desktop_rebuilds_public_options_for_real_provider_input(composed, monkeypatch):
    skills = SkillLoader.load_all(Path(__file__).resolve().parents[3] / "data" / "skills")
    monkeypatch.setattr(SkillRegistry, "_skills", {skill.name: skill for skill in skills})
    allowed = QUERY_NAMES - {"lookup_terminology"}
    runtime, detached = _prepare(composed, lambda ctx, req: allowed)
    messages, tools = runtime.prepare(detached)
    state = next(
        json.loads(m["content"])["decision_context"]
        for m in reversed(messages)
        if '"kind":"request_decision_context"' in m.get("content", "")
    )
    assert state["workspace_snapshot"] == "current view"
    assert state["investigation_services"] == ["review"]
    assert state["investigation_templates"] == [{"name": "dialogue"}]
    assert state["investigation_sources"] == ["input"]
    assert state["investigation_remaining_tokens"] == PARENT_TOKEN_LIMIT
    assert state["investigation_queries"] == _queries(tools) == sorted(allowed)
    assert _queries(detached.tools) == sorted(QUERY_NAMES)
    names = {skill["name"] for skill in state["investigation_skills"]}
    assert "dialogue_review" in names and "terminology_review" not in names
    assert "private-provider-value" not in str(messages)
    description = next(tool.description for tool in tools if tool.name == DELEGATE)
    assert all(word in description for word in ("read-only", "parallel", "budget", "confirmation", "coverage"))
    assert all(t.name not in QUERY_NAMES for t in tools)


def test_expired_scope_does_not_send_launch_controls_or_catalog(composed):
    def denied(ctx, request):
        raise PermissionError("revoked")

    runtime, detached = _prepare(composed, denied)
    messages, tools = runtime.prepare(detached)
    assert {DELEGATE, RESUME_AGENT, SEND_MESSAGE}.isdisjoint(t.name for t in tools)
    assert "investigation_" not in str(messages)


def test_desktop_requires_its_main_model_even_when_other_services_remain(composed):
    runtime, detached = _prepare(composed, lambda ctx, req: QUERY_NAMES)
    runtime.service.agent_runtime.desktop = True
    runtime.service.agent_runtime.models.default_service_id = "default"
    messages, tools = runtime.prepare(detached)
    assert {DELEGATE, RESUME_AGENT, SEND_MESSAGE}.isdisjoint(t.name for t in tools)
    assert "investigation_" not in str(messages)


def test_revocation_during_compaction_prevents_stale_dispatch(composed):
    checks = iter((QUERY_NAMES, ()))
    runtime, detached = _prepare(composed, lambda ctx, req: next(checks))
    with pytest.raises(PreparationWait, match="CONTEXT_SCOPE_CHANGED"):
        runtime.prepare(detached)


def test_disabling_runtime_leaves_only_explicitly_requested_history_controls():
    agents = SimpleNamespace(enabled=False, messaging_enabled=True, resume_enabled=True)

    def controls(stage, history=False):
        tools = build_native_tool_definitions(
            request_stage=stage,
            delegation=True,
            agent_results=history,
            agent_runtime=agents,
        )
        return AGENT_CONTROLS.intersection(t.name for t in tools)

    assert not controls("execution") and not controls("routing", True) and not controls(None, True)
    assert controls("execution", True) == {READ_AGENT, CANCEL_AGENT}
