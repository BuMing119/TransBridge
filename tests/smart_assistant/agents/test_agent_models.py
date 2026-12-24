# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offline service selection, isolated instances, and competing limits."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from threading import Event

import pytest

from tests.application.assistant_requests.test_agent_delegation import setup
from transbridge.application.assistant_agents.models import AgentTask
from transbridge.application.assistant_agents.options import AgentOptionError
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.assistant_requests.agent_delegation import admit_delegation
from transbridge.application.tasks import TaskRuntime
from transbridge.application.translation.ai_request_budget import AiRequestBudget, AiRequestCancelledError
from transbridge.bootstrap.adapters import SystemClock, UuidGenerator
from transbridge.config.llm import LLMConfig
from transbridge.infra.limited_llm_client import LimitedLLMClient
from transbridge.smart_assistant.agents import AgentModels, AgentTemplates
from transbridge.smart_assistant.agents.agent_options import resolve_options
from transbridge.smart_assistant.agents.agent_runtime import AgentRuntime
from transbridge.smart_assistant.context_budget import ContextBudget

from .test_agent_loop import Script, call, make_entry, respond

pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]


def configured(model="configured", *, revision=4, window=16384, cap=1):
    cfg = LLMConfig(
        model=model, api_key="test-key", assistant_context_window=window, max_output_tokens=192, max_concurrent=cap
    )
    cfg.config_revision = revision
    return cfg


def test_model_binding_recomputes_window_and_creates_independent_clients(tmp_path):
    cfg = configured()
    services = {"review": cfg, "other": configured("other", window=8192)}
    calls = []

    def make_client(config):
        calls.append((config.model, config.llm_max_retries))
        return object()

    models = AgentModels(services, client_factory=make_client)
    outbound = AiRequestBudget(3)
    (tmp_path / "proof.toml").write_text('[task]\nservice_id="review"', encoding="utf-8")
    templates = AgentTemplates(tmp_path)
    tools = ("read_entries",)

    def options(**kwargs):
        return resolve_options(
            AgentTask("read", ("answer",), tools, **kwargs),
            parent=tools,
            available=tools,
            templates=templates,
            models=models,
            window=ContextBudget(context_window=4096),
            client_factory=lambda: pytest.fail("unexpected fallback"),
            outbound=outbound,
        )

    assert models.catalog() == ("other", "review")
    first = options(template="proof")
    second = options(template="proof")
    other = options(service_id="other")
    assert not calls
    assert first.task.service_id == "review" and first.config_revision == 4
    assert first.window.context_window == 16384 and first.window.output_reserve == 192
    assert other.window.context_window == 8192
    assert options().window.context_window == 4096
    assert "test-key" not in repr(first)
    cfg.model = "later"
    cfg.config_revision = 5
    assert first.client_factory() is not second.client_factory()
    assert calls == [("configured", 0), ("configured", 0)]

    models.reload(services)
    with pytest.raises(AgentOptionError, match="已变更"):
        first.require_current()
    with pytest.raises(AgentOptionError):
        first.client_factory()
    other.require_current()
    assert options(template="proof").config_revision == 5
    models.reload({})
    with pytest.raises(AgentOptionError):
        options(service_id="review")
    assert len(calls) == 2


@pytest.mark.parametrize(
    "changes",
    [
        {"max_concurrent": 0},
        {"assistant_context_window": -1},
        {"api_key": ""},
        {"model": ""},
        {"base_url": "not an endpoint"},
        {"provider": "unknown"},
        {"max_output_tokens": -1},
        {"config_revision": False},
    ],
)
def test_unavailable_models_are_not_advertised_and_never_fall_back(changes):
    cfg = configured()
    for key, value in changes.items():
        setattr(cfg, key, value)
    models = AgentModels(
        {"broken": cfg, "other": configured()}, client_factory=lambda *_: pytest.fail("provider access")
    )
    assert models.catalog() == ("other",)
    with pytest.raises(AgentOptionError) as error:
        models.resolve("broken", outbound=AiRequestBudget(1))
    assert "test-key" not in str(error.value)


def test_service_queue_never_holds_global_slot_and_cancellation_does_not_spend():
    total = AiRequestBudget(2)
    models = AgentModels({"a": configured(), "b": configured("other", cap=2)})
    first = models.resolve("a", outbound=total)
    sibling = models.resolve("a", outbound=total)
    other = models.resolve("b", outbound=total)
    waiting = Event()
    cancelled = Event()

    def check():
        waiting.set()
        return cancelled.is_set()

    with ThreadPoolExecutor(max_workers=1) as pool, first.outbound.acquire(lane_key="first"):
        queued = pool.submit(sibling.outbound.acquire, lane_key="sibling", timeout=3, is_cancelled=check)
        try:
            assert waiting.wait(1)
            with other.outbound.acquire(lane_key="other", timeout=1):
                assert total.snapshot().in_flight == 2
                with pytest.raises(TimeoutError):
                    other.outbound.acquire(lane_key="excess", timeout=0)
        finally:
            cancelled.set()
            sibling.outbound.notify_state_changed()
        with pytest.raises(AiRequestCancelledError):
            queued.result(timeout=2)
    assert total.snapshot().in_flight == total.snapshot().waiting == 0


def test_reloading_service_does_not_reset_live_capacity_or_admit_a_stale_client():
    total = AiRequestBudget(2)
    service = AgentModels({"a": configured()})
    previous = service.resolve("a", outbound=total)
    with previous.outbound.acquire():
        service.reload({"a": configured(revision=5)})
        current = service.resolve("a", outbound=total)
        with pytest.raises(TimeoutError):
            current.outbound.acquire(timeout=0)
    with pytest.raises(AgentOptionError):
        previous.outbound.acquire(timeout=0)
    script = Script(lambda messages: call("read_entries", {}))
    client = LimitedLLMClient(script, current.outbound, lane_key="new")
    client.chat_stream_with_tools([], 128, [], None, send_permit=lambda _: nullcontext())
    assert len(script.sent) == 1 and total.snapshot().in_flight == 0


def test_template_service_restriction_change_revokes_old_selection(tmp_path):
    models = AgentModels({"a": configured(), "b": configured("other")})
    template = tmp_path / "review.toml"
    template.write_text('[task]\nservice_id="a"', encoding="utf-8")
    templates = AgentTemplates(tmp_path)
    tools = ("read_entries",)
    options = resolve_options(
        AgentTask("read", ("answer",), tools, template="review"),
        parent=tools,
        available=tools,
        templates=templates,
        models=models,
        window=ContextBudget(),
        client_factory=lambda: pytest.fail("unexpected fallback"),
        outbound=AiRequestBudget(1),
    )
    template.write_text('[task]\nservice_id="b"', encoding="utf-8")
    templates.reload()
    with pytest.raises(AgentOptionError, match="服务已变化"):
        options.require_current()


@pytest.mark.parametrize("second_service", ["review", "missing", "tiny"])
def test_template_batch_freezes_config_without_spending_when_one_model_is_invalid(composed, tmp_path, second_service):
    service, context, admission, parent = setup(composed)
    grants = {"query_scoped_entries", "read_entries"}
    for spec in parent["tool_calls"][0]["arguments"]["tasks"]:
        spec.update(template="proof", service_id="review", tools=sorted(grants))
    parent["tool_calls"][0]["arguments"]["tasks"][1]["service_id"] = second_service
    (tmp_path / "proof.toml").write_text(
        '[meta]\nversion="1.1"\n[tools]\nallowed=["read_entries","query_scoped_entries"]', encoding="utf-8"
    )
    row = make_entry(original="A", translation="甲")
    scope = AgentScope(
        source_id="source", version="v1", keys=(row.identity,), read_batch=lambda keys: [row], current=lambda: True
    )
    clients = []

    def factory(config):
        assert config.model == "fake"
        client = Script(respond)
        clients.append(client)
        return client

    runtime = AgentRuntime(
        service,
        TaskRuntime(id_generator=UuidGenerator(), clock=SystemClock()),
        scope_for=lambda c, r: scope,
        grants_for=lambda c, r: grants,
        enabled=True,
        client_factory=lambda: pytest.fail("unexpected fallback"),
        window=ContextBudget(context_window=1),
        outbound=AiRequestBudget(2),
        templates=AgentTemplates(tmp_path),
        models=AgentModels(
            {"review": configured("fake"), "tiny": configured("other", window=1)}, client_factory=factory
        ),
    )
    service.agent_runtime = runtime
    done = Event()

    def changed(session_id):
        if not service.requests(service.state(context))[0].unsettled:
            done.set()

    service.subscribe(changed)
    receipt = admit_delegation(service, context, admission, parent, runtime.for_request(context, admission))
    service.scheduler.release(admission)
    if second_service != "review":
        assert receipt["is_error"]
        if second_service == "missing":
            assert "未配置" in receipt["content"]
        assert not clients and not service.state(context).get("agent_usage")
        return
    assert not receipt["is_error"]
    assert done.wait(8)
    state = service.state(context)
    assert "test-key" not in repr(state)
    (request,) = service.requests(state)
    assert len(clients) == len(request.dispatches) == 2 and clients[0] is not clients[1]
    assert len(state["agent_usage"]) == 6 and all(
        item["reserved_output"] == 192 for item in state["agent_usage"].values()
    )
    for dispatch in request.dispatches:
        assert dispatch.status == "completed"
        grant = dispatch.delegation
        assert (grant.template, grant.template_version, grant.service_id, grant.config_revision) == (
            "proof",
            "1.1",
            "review",
            4,
        )
