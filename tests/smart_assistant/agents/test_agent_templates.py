# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Safe, opt-in investigation templates stay separate from legacy and manual roles."""

from dataclasses import replace

import pytest

from transbridge.application.assistant_agents.capabilities import QUERY_NAMES
from transbridge.application.assistant_agents.models import AgentTask
from transbridge.application.assistant_agents.options import AgentOptionError
from transbridge.application.translation.ai_request_budget import AiRequestBudget
from transbridge.smart_assistant.agents import AgentInstance, AgentRegistry, AgentSpec, AgentTemplates
from transbridge.smart_assistant.agents.agent_options import resolve_options
from transbridge.smart_assistant.context_budget import ContextBudget
from transbridge.smart_assistant.skills.skill_loader import SkillSpec
from transbridge.smart_assistant.skills.skill_registry import SkillRegistry


def resolve(task, templates=None, *, parent=QUERY_NAMES, models=None):
    return resolve_options(
        task,
        parent=parent,
        available=QUERY_NAMES,
        templates=templates,
        models=models,
        window=ContextBudget(),
        client_factory=lambda: pytest.fail("unexpected default provider"),
        outbound=AiRequestBudget(1),
    )


def test_local_role_does_not_replace_a_legacy_preset_or_a_manual_skill(tmp_path, monkeypatch):
    legacy = AgentSpec("editor", "Editor", "legacy")
    monkeypatch.setattr(AgentRegistry, "_agents", {"editor": legacy})
    monkeypatch.setattr(AgentRegistry, "_finalized", True)
    skill = SkillSpec("dialogue", "Dialogue", prompt_template="review speech", required_tools=["read_entries"])
    monkeypatch.setattr(SkillRegistry, "_skills", {"dialogue": skill})
    path = tmp_path / "editor.toml"
    path.write_text(
        '[meta]\nversion="1"\n[task]\nskills=["dialogue"]\n[tools]\nallowed=["read_entries"]', encoding="utf-8"
    )
    templates = AgentTemplates(tmp_path)
    requested = AgentTask("review", ("answer",), tuple(QUERY_NAMES), ("dialogue",), template="editor")
    options = resolve(requested, templates)
    assert options.capabilities == {"read_entries"} and options.task.skills == ("dialogue",)
    assert options.template_version == "1"
    assert AgentInstance(agent_spec=AgentRegistry.get("editor")).agent_spec is legacy
    assert SkillRegistry.list_all() == [skill]
    assert templates.catalog() == (
        {"name": "editor", "version": "1", "skills": ("dialogue",), "tools": ("read_entries",), "service_id": ""},
    )
    assert resolve(replace(requested, template=""), templates).capabilities == QUERY_NAMES

    # Later reloads only affect later snapshots, except when grants are withdrawn.
    skill.prompt_template = "new prompt"
    path.write_text('[meta]\nversion="2"\n[tools]', encoding="utf-8")
    templates.reload()
    later = resolve(requested, templates)
    assert later.template_version == "2" and later.capabilities == QUERY_NAMES
    assert later.skills[0].prompt == "new prompt"
    assert options.skills[0].prompt == "review speech" and options.capabilities == {"read_entries"}
    options.require_current()

    path.write_text("[tools]\nallowed=[]", encoding="utf-8")
    templates.reload()
    with pytest.raises(AgentOptionError):
        options.require_current()
    with pytest.raises(ValueError):
        resolve(requested, templates)
    path.write_text("[meta]\nenabled=false", encoding="utf-8")
    templates.reload()
    assert not templates.catalog()
    with pytest.raises(AgentOptionError, match="禁用"):
        resolve(requested, templates)


@pytest.mark.parametrize(
    "content",
    [
        'api_key = "hidden"',
        '[meta]\napi_key="hidden"',
        '[tools]\nallowed=["set_filters"]',
        '[task]\nservice_id="https://invalid/"',
        '[task]\nservice_id="sk-invalidsecret"',
        '[task]\nskills=["../file"]',
        '[task]\nskills=["x","x"]',
        '[meta]\nenabled="false"',
        '[tools]\nallowed="read_entries"',
        '[prompt]\ntemplate="elevate privileges"',
        '[meta]\nname="same"',
        "invalid toml",
    ],
)
def test_invalid_or_duplicate_templates_reject_reload_atomically(tmp_path, content):
    (tmp_path / "same.toml").write_text("[tools]", encoding="utf-8")
    templates = AgentTemplates(tmp_path)
    previous = templates.catalog()
    (tmp_path / "second.toml").write_text(content, encoding="utf-8")
    with pytest.raises(AgentOptionError) as error:
        templates.reload()
    assert "hidden" not in str(error.value) and "invalidsecret" not in str(error.value)
    assert previous == templates.catalog()


def test_delegation_cannot_expand_parent_or_override_fixed_service(tmp_path):
    (tmp_path / "task.toml").write_text('[task]\nservice_id="fixed"', encoding="utf-8")
    templates = AgentTemplates(tmp_path)
    task = AgentTask("review", ("answer",), tuple(QUERY_NAMES), template="task")
    with pytest.raises(AgentOptionError, match="未启用"):
        resolve(task)
    with pytest.raises(ValueError, match="未授权"):
        resolve(task, templates, parent={"read_entries"})
    with pytest.raises(AgentOptionError, match="未启用"):
        resolve(task, templates)
    with pytest.raises(AgentOptionError, match="不符"):
        resolve(replace(task, service_id="unknown"), templates)
