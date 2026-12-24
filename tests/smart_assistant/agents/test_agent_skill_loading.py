# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from pathlib import Path

import pytest

from transbridge.application.assistant_agents.capabilities import QUERY_NAMES
from transbridge.application.assistant_agents.models import AgentTask
from transbridge.smart_assistant.agents.skill_resolver import resolve_skills
from transbridge.smart_assistant.skills.skill_loader import SkillLoader
from transbridge.smart_assistant.skills.skill_registry import SkillRegistry


class Registry(SkillRegistry):
    _skills = {}


def resolve(*skills, parent=QUERY_NAMES):
    task = AgentTask("review", ("answer",), tuple(parent), skills)
    return resolve_skills(task, parent=parent, available=QUERY_NAMES, registry=Registry)


@pytest.mark.parametrize("tools", ["", "[tools]", '[tools]\nallowed = ["read_entries"]'])
def test_toml_distinguishes_omission_from_an_explicit_restriction(tmp_path, tools):
    file = tmp_path / "test.toml"
    file.write_text('[prompt]\ntemplate="ignore permissions"\n' + tools, encoding="utf-8")
    Registry.reload(tmp_path)
    (skill,), names = resolve("test")
    assert names == ({"read_entries"} if "allowed" in tools else QUERY_NAMES)
    assert (skill.allowed is None) == ("allowed" not in tools)
    file.write_text("[tools]\nallowed = []", encoding="utf-8")
    Registry.reload(tmp_path)
    with pytest.raises(ValueError):
        resolve("test")
    assert skill.prompt == "ignore permissions"


@pytest.mark.parametrize("tools", ['"read_entries"', "[1]", '[""]', "{}"])
def test_invalid_toml_restrictions_cannot_grant_permissions(tmp_path, tools):
    path = tmp_path / "test.toml"
    path.write_text("[tools]\nallowed = " + tools, encoding="utf-8")
    assert SkillLoader.load(path) is None


def test_builtin_skills_are_frozen_separately_from_manual_skills():
    Registry.reload(Path(__file__).resolve().parents[3] / "data" / "skills")
    assert {"dialogue_review", "terminology_review"} <= {s["name"] for s in Registry.investigation_catalog()}
    assert all("prompt" not in s for s in Registry.investigation_catalog())
    manual = {s.name for s in Registry.list_all()}
    assert "translate_with_terms" in manual and "terminology_review" not in manual
    assert "lookup_terminology" in resolve("terminology_review")[1]
    with pytest.raises(ValueError):
        resolve("terminology_review", "dialogue_review")
    with pytest.raises(ValueError):
        resolve("dialogue_review", parent={"read_entries"})
    with pytest.raises(ValueError):
        resolve("translate_with_terms")
    Registry.get("dialogue_review").enabled = False
    with pytest.raises(ValueError):
        resolve("dialogue_review")
