# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offline service selection, isolated instances, and competing limits."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from threading import Event

import pytest

from tests.application.assistant_requests.test_agent_delegation import setup
from tests.config.preset_support import investigation_presets
from transbridge.application.assistant_agents.model_choice import ModelMenu
from transbridge.application.assistant_agents.models import AgentTask
from transbridge.application.assistant_agents.options import AgentOptionError
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.assistant_requests.agent_delegation import admit_delegation
from transbridge.application.tasks import TaskRuntime
from transbridge.application.translation.ai_request_budget import AiRequestBudget, AiRequestCancelledError
from transbridge.bootstrap.adapters import SystemClock, UuidGenerator
from transbridge.config.llm import LLMConfig
from transbridge.infra.limited_llm_client import LimitedLLMClient
from transbridge.smart_assistant.agents import AgentModels
from transbridge.smart_assistant.agents.agent_options import resolve_options
from transbridge.smart_assistant.agents.agent_runtime import AgentRuntime
from transbridge.smart_assistant.agents.service_budget import account_budget
from transbridge.smart_assistant.context_budget import ContextBudget

from .test_agent_loop import Script, call, make_entry, respond

pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]


def test_desktop_model_keys_and_explicit_names_must_match_each_task(tmp_path):
    store = investigation_presets(tmp_path)
    choices = store.catalog(for_subtasks=True).choices
    fast, proof = choices
    menu = ModelMenu.create(choices, proof)
    first, second = menu.public()["investigation_services"]
    source = "术语交给快速，语气用精校"
    assert menu.select(first["key"], source=source, goal="检查术语") == fast
    assert menu.select(second["key"], source=source, goal="检查人物语气") == proof
    assert menu.select("", source="检查台词", goal="台词") == proof
    assert menu.select("", source="用快速检查术语", goal="术语") == fast
    assert menu.select(first["key"], source="尽量节省用量", goal="术语") == fast
    assert menu.select(first["key"], source="由你选择合适的模型，尽量节省用量", goal="术语") == fast
    assert menu.select(second["key"], source="用精校重查", goal="术语", previous_id=fast.preset_id) == proof
    with pytest.raises(AgentOptionError):
        menu.select(second["key"], source="重查", goal="术语", previous_id=fast.preset_id)
    with pytest.raises(AgentOptionError):
        menu.select(first["key"], source=source, goal="检查语气")
    with pytest.raises(AgentOptionError):
        menu.select(first["key"], source=source, goal="检查台词")
    with pytest.raises(AgentOptionError):
        menu.select(second["key"], source="术语用私人", goal="术语")
    for text in ("术语不要用快速", "术语用快速专业版", "术语由私人检查", "术语让私人检查", "术语不用快速"):
        with pytest.raises(AgentOptionError):
            menu.select(first["key"], source=text, goal="术语")
    with pytest.raises(AgentOptionError):
        menu.select(first["key"], source="术语用快速、语气用精校", goal="语气")
    with pytest.raises(AgentOptionError):
        menu.select(first["key"], source="术语检查模型：私人", goal="术语", known_names=("私人",))
    assert menu.select(second["key"], source="术语用私人、语气用精校", goal="语气") == proof
    with pytest.raises(AgentOptionError):
        menu.select(fast.preset_id, source=source, goal="术语")
    with pytest.raises(AgentOptionError):
        ModelMenu.create(choices, proof).select(first["key"], source=source, goal="术语")
    private = store.catalog().choices[-1]
    with pytest.raises(AgentOptionError):
        ModelMenu.create(choices, private).select("", source="检查台词", goal="台词")
    assert ModelMenu.create((fast,), private).select("", source="检查台词", goal="台词") == fast


@pytest.mark.parametrize("change", ["delete", "key", "address", "model", "disable", "revoke"])
def test_service_revalidation_ignores_rename_and_unrelated_edits_but_stops_stale_sends(tmp_path, change):
    store = investigation_presets(tmp_path)
    fast, proof = store.catalog(for_subtasks=True).choices
    models = AgentModels({}, client_factory=lambda config: config)
    outbound = AiRequestBudget(2)
    current = models.resolve_preset(store, fast, outbound=outbound)
    other = models.resolve_preset(store, proof, outbound=outbound)
    original = store.load().get(fast.preset_id)
    renamed = store.save(replace(original, name="新名称"), expected_revision=store.load().revision)
    with current.outbound.acquire():
        assert current.client_factory().model == original.model
    if change == "delete":
        store.delete(fast.preset_id, expected_revision=store.load().revision)
    else:
        updates = {
            "key": {},
            "address": {"base_url": "https://new.test/v1"},
            "model": {"model": "new-model"},
            "disable": {"enabled": False},
            "revoke": {"allow_subtasks": False},
        }[change]
        store.save(
            replace(renamed, **updates),
            api_key="new-key" if change in {"key", "address"} else "",
            expected_revision=store.load().revision,
        )
    with pytest.raises(AgentOptionError):
        current.outbound.acquire()
    with pytest.raises(AgentOptionError):
        current.client_factory()
    assert outbound.snapshot().in_flight == 0
    other.require_current()


def test_presets_share_live_account_limit_across_windows_and_main_agent(tmp_path):
    store = investigation_presets(tmp_path, shared=True)
    fast, proof = store.catalog(for_subtasks=True).choices
    first = AgentModels({}).resolve_preset(store, fast, outbound=AiRequestBudget(2))
    sibling = AgentModels({}).resolve_preset(store, proof, outbound=AiRequestBudget(2))
    main = account_budget(None, proof.account_id, 1, lambda: None)
    with main.acquire(), pytest.raises(TimeoutError):
        first.outbound.acquire(timeout=0)
    with first.outbound.acquire(), pytest.raises(TimeoutError):
        sibling.outbound.acquire(timeout=0)
    with sibling.outbound.acquire():
        assert sibling.outbound.snapshot().in_flight == 1


def configured(model="configured", *, revision=4, window=16384, cap=1):
    cfg = LLMConfig(
        model=model, api_key="test-key", assistant_context_window=window, max_output_tokens=192, max_concurrent=cap
    )
    cfg.config_revision = revision
    return cfg


def test_model_binding_recomputes_window_and_creates_independent_clients():
    cfg = configured()
    services = {"review": cfg, "other": configured("other", window=8192)}
    calls = []

    def make_client(config):
        calls.append((config.model, config.llm_max_retries))
        return object()

    models = AgentModels(services, client_factory=make_client)
    outbound = AiRequestBudget(3)
    tools = ("read_entries",)

    def options(**kwargs):
        return resolve_options(
            AgentTask("read", ("answer",), tools, **kwargs),
            parent=tools,
            available=tools,
            models=models,
            window=ContextBudget(context_window=4096),
            client_factory=lambda: pytest.fail("unexpected fallback"),
            outbound=outbound,
        )

    assert models.catalog() == ("other", "review")
    first = options(service_id="review")
    second = options(service_id="review")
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
    assert options(service_id="review").config_revision == 5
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


@pytest.mark.parametrize("second_service", ["review", "missing", "tiny"])
def test_batch_freezes_config_without_spending_when_one_model_is_invalid(composed, second_service):
    service, context, admission, parent = setup(composed)
    grants = {"query_scoped_entries", "read_entries"}
    for spec in parent["tool_calls"][0]["arguments"]["tasks"]:
        spec.update(service_id="review", tools=sorted(grants))
    parent["tool_calls"][0]["arguments"]["tasks"][1]["service_id"] = second_service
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
        assert (grant.service_id, grant.config_revision) == ("review", 4)
