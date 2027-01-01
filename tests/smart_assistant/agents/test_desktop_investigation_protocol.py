# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exercise the actual foreground context rebuild and native investigation menu."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.application.assistant_requests.test_request_repository import _proposal
from tests.config.preset_support import investigation_presets
from tests.routing_fixtures import apply_routing_fixture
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
from transbridge.application.assistant_requests.models import ModelBinding
from transbridge.config.llm import LLMConfig
from transbridge.smart_assistant.agents.desktop import DesktopAgentCatalog
from transbridge.smart_assistant.context_budget import ContextBudget
from transbridge.smart_assistant.context_runtime import ContextRuntime
from transbridge.smart_assistant.native_tools import build_native_tool_definitions
from transbridge.smart_assistant.request_model_input import RequestModelInput
from transbridge.smart_assistant.request_router import routing_messages
from transbridge.smart_assistant.skills.skill_loader import SkillLoader
from transbridge.smart_assistant.skills.skill_registry import SkillRegistry

pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]


def _queries(tools):
    schema = next(tool.input_schema for tool in tools if tool.name == DELEGATE)
    return schema["properties"]["tasks"]["items"]["properties"]["tools"]["items"]["enum"]


def _prepare(composed, grants_for, *, binding=None):
    _, service, context = composed
    service.accept_input(context, "检查台词", selection={}, command_id="input", model_binding=binding)
    batch = service.prepare_batch(context)
    apply_routing_fixture(service, context, batch.batch_id, _proposal(batch))
    (request,) = service.requests(service.state(context))
    agents = SimpleNamespace(
        enabled=True,
        messaging_enabled=True,
        resume_enabled=True,
        grants_for=grants_for,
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
    assert "investigation_templates" not in state
    # A new request is not an explicit supplement to an active check.
    assert state["investigation_sources"] == []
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


def test_unconfigured_desktop_does_not_start_agents(composed):
    runtime, detached = _prepare(composed, lambda ctx, req: QUERY_NAMES)
    runtime.service.agent_runtime.desktop = True
    runtime.service.agent_runtime.models.default_service_id = "default"
    messages, tools = runtime.prepare(detached)
    assert {DELEGATE, RESUME_AGENT, SEND_MESSAGE}.isdisjoint(t.name for t in tools)
    assert "investigation_" not in str(messages)


def test_public_directory_without_selection_matches_authorized_task_projection(composed, tmp_path):
    _, service, context = composed
    store = investigation_presets(tmp_path)
    catalog = DesktopAgentCatalog(lambda *_: pytest.fail("catalog connected to a service"))
    assert catalog.update(None, store=store)
    binding = ModelBinding.capture(store.catalog().choices[1])
    service.accept_input(context, "有哪些模型可用？", selection={}, command_id="query")
    batch = service.prepare_batch(context)
    public = catalog.public_catalog(batch.batch_id, binding)
    routed = routing_messages(batch, (), model_catalog=public)
    model_data = json.loads(routed[-1]["content"])["model_catalog"]
    assert model_data["main_model"] == "精校"
    assert not service.requests(service.state(context))
    assert all(
        secret not in str(routed)
        for secret in (
            "私人",
            "private-test",
            "global-only",
            "local-only",
            ".test/",
            binding.account_id,
            binding.preset_id,
        )
    )
    services = model_data["investigation_services"]
    assert [s["name"] for s in services] == ["快速", "精校"]
    assert all(set(s) == {"key", "name", "purpose"} for s in services)
    assert services[0]["purpose"] == "适合低成本术语检查"
    other = catalog.public_catalog("another-turn", binding)["investigation_services"]
    assert not {s["key"] for s in services}.intersection(s["key"] for s in other)
    assert all((a["name"], a["purpose"]) == (b["name"], b["purpose"]) for a, b in zip(services, other, strict=True))


def test_main_only_account_never_becomes_a_child_by_default(composed, tmp_path):
    store = investigation_presets(tmp_path)
    private = ModelBinding.capture(store.catalog().choices[-1])
    runtime, detached = _prepare(composed, lambda ctx, req: QUERY_NAMES, binding=private)
    agents = runtime.service.agent_runtime
    agents.desktop = True
    agents.desktop_catalog = DesktopAgentCatalog(lambda *_: pytest.fail("provider access"))
    agents.desktop_catalog.update(None, store=store)
    messages, tools = runtime.prepare(detached)
    assert DELEGATE in {t.name for t in tools}
    state = next(
        json.loads(m["content"])["decision_context"]
        for m in reversed(messages)
        if '"kind":"request_decision_context"' in m.get("content", "")
    )
    assert state["main_model"] == "私人"
    assert [s["name"] for s in state["investigation_services"]] == ["快速", "精校"]
    assert all(
        secret not in str(messages) for secret in ("不可公开", "private-test", private.account_id, private.preset_id)
    )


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
