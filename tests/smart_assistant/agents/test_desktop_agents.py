# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offline desktop defaults, model changes and local customizations."""

from threading import Event

import pytest

from tests.application.assistant_requests.test_agent_delegation import setup
from transbridge.application.assistant_agents.models import AgentTask
from transbridge.application.assistant_agents.options import AgentOptionError
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.assistant_requests.agent_delegation import admit_delegation
from transbridge.application.assistant_requests.agent_resume import Continuation
from transbridge.application.tasks import TaskRuntime
from transbridge.bootstrap.adapters import SystemClock, UuidGenerator
from transbridge.smart_assistant.agents.agent_options import resolve_options
from transbridge.smart_assistant.agents.agent_runtime import AgentRuntime
from transbridge.smart_assistant.agents.desktop import desktop_agent_resources, update_desktop_agents

from .test_agent_loop import Script, make_entry, respond
from .test_agent_models import configured

pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]


def _runtime(directory=None, *, factory=lambda config: config, service=None, scope=None):
    resources = desktop_agent_resources(directory=directory, client_factory=factory)
    assert resources.pop("projects_enabled") is True
    return AgentRuntime(
        service,
        TaskRuntime(id_generator=UuidGenerator(), clock=SystemClock()),
        scope_for=lambda c, r: scope,
        grants_for=lambda c, r: {"query_scoped_entries", "read_entries"},
        **resources,
    )


def _options(runtime, **kwargs):
    tools = ("read_entries",)
    return resolve_options(
        AgentTask("review", ("answer",), tools, **kwargs),
        parent=tools,
        available=tools,
        models=runtime.models,
        templates=runtime.templates,
        outbound=runtime.outbound,
        client_factory=runtime.client_factory,
        window=runtime.window,
    )


def test_default_startup_needs_no_io_and_missing_config_cannot_launch(tmp_path, monkeypatch):
    from transbridge.smart_assistant.agents import desktop

    monkeypatch.setattr(desktop, "get_data_dir", lambda: pytest.fail("startup storage access"))
    runtime = _runtime()
    assert (
        runtime.desktop
        and runtime.enabled
        and runtime.messaging_enabled
        and runtime.resume_enabled
        and runtime.edits_enabled
    )
    assert not update_desktop_agents(runtime, None)
    with pytest.raises(AgentOptionError):
        _options(runtime)
    monkeypatch.setattr(desktop, "get_data_dir", lambda: tmp_path)
    config = configured()
    assert update_desktop_agents(runtime, config)
    assert not (tmp_path / "assistant").exists()
    current = _options(runtime)
    assert current.task.service_id == "default"
    assert current.window.context_window == config.assistant_context_window
    assert current.config_revision == config.config_revision
    assert current.client_factory().model == config.model
    assert current.client_factory() is not current.client_factory()
    assert update_desktop_agents(runtime, config.copy_for_execution())
    current.require_current()
    config.api_key = ""
    assert not update_desktop_agents(runtime, config)
    assert not runtime.models.catalog()
    with pytest.raises(AgentOptionError):
        current.require_current()


def test_runtime_reload_respects_live_capacity_across_models_and_config_changes(tmp_path):
    runtime = _runtime(tmp_path)
    templates = tmp_path / "templates"
    templates.mkdir()
    template = templates / "proof.toml"
    template.write_text('[task]\nservice_id="review"', encoding="utf-8")
    models = tmp_path / "models.toml"
    models.write_text('[models]\nreview = "vendor/fast"', encoding="utf-8")
    config = configured(cap=1)
    assert update_desktop_agents(runtime, config)
    assert runtime.models.catalog() == ("default", "review")
    assert "vendor" not in repr(runtime.templates.catalog())
    main = _options(runtime)
    other = _options(runtime, template="proof")
    assert other.client_factory().model == "vendor/fast"
    assert other.window.context_window != main.window.context_window
    with main.outbound.acquire():
        with pytest.raises(TimeoutError):
            other.outbound.acquire(timeout=0)
        config.model = "current"
        assert update_desktop_agents(runtime, config)
        with pytest.raises(AgentOptionError):
            main.client_factory()
        with pytest.raises(TimeoutError):
            _options(runtime).outbound.acquire(timeout=0)
    assert _options(runtime).client_factory().model == "current"
    models.write_text('[models]\nreview = "new"', encoding="utf-8")
    assert update_desktop_agents(runtime, config)
    with pytest.raises(AgentOptionError):
        other.require_current()
    fresh = _options(runtime, template="proof")
    assert fresh.client_factory().model == "new"
    template.unlink()
    assert update_desktop_agents(runtime, config)
    with pytest.raises(AgentOptionError):
        fresh.require_current()


@pytest.mark.parametrize(
    "data",
    [
        'api_key = "private"',
        '[models]\ndefault = "redirect"',
        '[models]\nx = "https://private/"',
        '[models]\nquick = "test-key"',
        '[models]\ntest-key = "model"',
        '[models]\nquick = {base_url = "private"}',
        "[models",
    ],
)
def test_invalid_local_files_never_replace_main_or_leak_data(tmp_path, caplog, data):
    runtime = _runtime(tmp_path)
    (tmp_path / "models.toml").write_text(data, encoding="utf-8")
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "bad.toml").write_text('api_key = "private"', encoding="utf-8")
    assert update_desktop_agents(runtime, configured())
    assert runtime.models.catalog() == ("default",)
    assert not runtime.templates.catalog()
    assert _options(runtime).client_factory().model == "configured"
    with pytest.raises(AgentOptionError):
        _options(runtime, service_id="quick")
    assert "private" not in caplog.text and "test-key" not in caplog.text


def test_default_and_selected_model_use_real_dispatch_and_parent_charges(composed, tmp_path):
    service, context, admission, parent = setup(composed)
    row = make_entry(original="A", translation="甲")
    scope = AgentScope(
        source_id="source", version="v1", keys=(row.identity,), read_batch=lambda keys: [row], current=lambda: True
    )
    calls = []

    def factory(config):
        calls.append(config.model)
        return Script(respond)

    runtime = _runtime(tmp_path, factory=factory, service=service, scope=scope)
    service.agent_runtime = runtime
    (tmp_path / "models.toml").write_text('[models]\nreview = "other"', encoding="utf-8")
    assert update_desktop_agents(runtime, configured("fake"))
    tasks = parent["tool_calls"][0]["arguments"]["tasks"]
    for spec in tasks:
        spec["tools"] = ["read_entries", "query_scoped_entries"]
    tasks[1]["service_id"] = "review"
    done = Event()

    def changed(session_id):
        if not service.requests(service.state(context))[0].unsettled:
            done.set()

    service.subscribe(changed)
    receipt = admit_delegation(service, context, admission, parent, runtime.for_request(context, admission))
    service.scheduler.release(admission)
    assert not receipt["is_error"]
    assert done.wait(8)
    state = service.state(context)
    assert sorted(calls) == ["fake", "other"]
    assert {u["service_id"] for u in state["agent_usage"].values()} == {"default", "review"}
    assert all(u["config_revision"] == 4 for u in state["agent_usage"].values())
    assert all(d.status == "completed" for d in service.requests(state)[0].dispatches)
    assert "test-key" not in repr(state)

    # Changing a model in the local catalog does not increment the INI revision.
    # A new attempt still has to match the original wire model.
    (request,) = service.requests(state)
    dispatch = request.dispatches[1]
    grant = dispatch.delegation
    task = AgentTask(
        grant.goal,
        dispatch.execution.item_ids,
        grant.tools,
        grant.skills,
        output=grant.output,
        service_id=grant.service_id,
    )
    (tmp_path / "models.toml").write_text('[models]\nreview = "new-model"', encoding="utf-8")
    assert update_desktop_agents(runtime, configured("fake"))
    continuation = Continuation(dispatch.run_id, "continue", grant, task, {})
    with pytest.raises(AgentOptionError, match="调查模型已变化"):
        runtime.for_request(context, admission).validate_batch(request, (task,), continuation=continuation)
    assert len(calls) == 2
