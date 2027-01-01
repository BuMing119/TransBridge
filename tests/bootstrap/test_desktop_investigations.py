# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exercise the actual desktop composition without changing embedded or headless callers."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from transbridge.application.assistant_requests.models import RequestItem, UserRequest
from transbridge.application.assistant_requests.scheduler import RequestScheduler
from transbridge.application.contracts import RequestContext
from transbridge.application.projects import ProjectProvisioningRequest
from transbridge.bootstrap.composition import build_runtime


def _build(tmp_path, *, settings=None, resources=None):
    return build_runtime(
        settings={
            "entrypoint": "gui",
            "persistence_v2_root": tmp_path / "data",
            "ui_config_path": tmp_path / "prefs.json",
            "translation_memory_root": tmp_path / "memory",
            **(settings or {}),
        },
        use_cases={"assistant_agent_resources": resources} if resources else {},
    )


def test_desktop_defaults_share_tasks_and_withdraw_project_before_delete(tmp_path, monkeypatch):
    runtime = _build(tmp_path)
    try:
        use_cases = runtime.use_cases
        agents = use_cases.resolve("gui_session_commands").assistant_requests.agent_runtime
        assert agents.desktop and agents.enabled and agents.edits_enabled
        assert agents.resume_enabled and agents.messaging_enabled
        assert agents.tasks is runtime.tasks and agents.projects is use_cases.resolve("assistant_agent_projects")
        assert agents.models.catalog() == () and not hasattr(agents, "templates")
        assert not (tmp_path / "data" / "assistant" / "agents").exists()
        context = RequestContext("gui", run_id="delete")
        created = use_cases.resolve("gui_project_commands").create_project(
            ProjectProvisioningRequest("临时工程"), context
        )
        assert created.is_success, created.diagnostics
        identity = use_cases.resolve("project_lifecycle").active.project_ref.identity.value
        close = Mock(wraps=agents.projects.close_project_id)
        monkeypatch.setattr(agents.projects, "close_project_id", close)
        result = use_cases.resolve("project_management").delete(identity, context, expected_name="临时工程")
        assert result.is_success, result.diagnostics
        close.assert_called_once_with(identity)
    finally:
        runtime.close()


def test_configured_desktop_never_reads_retired_agent_directory(tmp_path, monkeypatch):
    from transbridge.config.llm import LLMConfig
    from transbridge.smart_assistant.agents.desktop import update_desktop_agents

    retired = tmp_path / "data" / "assistant" / "agents"
    (retired / "templates").mkdir(parents=True)
    (retired / "templates" / "tone.toml").write_text('[task]\nservice_id="review"', encoding="utf-8")
    (retired / "models.toml").write_text('[models]\nreview="obsolete"', encoding="utf-8")

    def checked(operation):
        def guarded(path, *args, **kwargs):
            if path.is_relative_to(retired):
                pytest.fail(f"Unexpected access to retired agent configuration: {path}")
            return operation(path, *args, **kwargs)

        return guarded

    for name in ("open", "iterdir", "stat"):
        monkeypatch.setattr(Path, name, checked(getattr(Path, name)))
    runtime = _build(tmp_path)
    try:
        agents = runtime.use_cases.resolve("gui_session_commands").assistant_requests.agent_runtime
        assert update_desktop_agents(agents, LLMConfig(model="configured", api_key="fixture-only"))
        assert agents.models.catalog() == ("default",)
    finally:
        runtime.close()


@pytest.mark.parametrize("entrypoint", ["cli", "mcp", None])
def test_non_desktop_runtimes_do_not_install_investigations(tmp_path, entrypoint):
    runtime = _build(tmp_path, settings={"entrypoint": entrypoint})
    try:
        assert "assistant_agent_resources" not in runtime.use_cases.names()
        assert "assistant_agent_projects" not in runtime.use_cases.names()
    finally:
        runtime.close()


def test_explicit_resources_take_precedence_in_desktop_runtime(tmp_path):
    from transbridge.application.translation.ai_request_budget import AiRequestBudget
    from transbridge.smart_assistant.context_budget import ContextBudget

    resources = dict(
        scope_for=Mock(),
        grants_for=Mock(),
        client_factory=Mock(),
        outbound=AiRequestBudget(1),
        window=ContextBudget(output_reserve=200),
        enabled=False,
    )
    runtime = _build(tmp_path, resources=resources)
    try:
        agents = runtime.use_cases.resolve("gui_session_commands").assistant_requests.agent_runtime
        assert not agents.desktop and not agents.enabled and agents.projects is None
        assert agents.outbound is resources["outbound"]
        resources["client_factory"].assert_not_called()
    finally:
        runtime.close()


def test_desktop_rollback_retains_the_history_service(tmp_path):
    runtime = _build(tmp_path, settings={"assistant_agents_enabled": False})
    try:
        agents = runtime.use_cases.resolve("gui_session_commands").assistant_requests.agent_runtime
        assert agents.desktop and not agents.enabled and not agents.edits_enabled
        assert agents.projects is not None
        assert agents.for_request(None, None) is None
    finally:
        runtime.close()


def test_turn_lease_uses_only_the_chosen_requests_tools():
    scheduler = RequestScheduler()
    scheduler.activate("s", "v")
    requests = tuple(UserRequest(name, "s", "review", (RequestItem("answer", "review"),)) for name in ("yes", "no"))
    for name in ("no", "yes", "no"):
        selection = scheduler.select_next_turn(
            "s",
            "v",
            requests,
            priority_request_ids=(name,),
            allowed_tools=("ordinary",),
            tools_by_request={"yes": ("ordinary", "delegate_agents")},
        )
        assert selection.admission.request_id == name
        assert ("delegate_agents" in selection.admission.allowed_tools) == (name == "yes")
        scheduler.release(selection.admission)
