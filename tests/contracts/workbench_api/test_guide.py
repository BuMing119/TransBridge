# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Keep the shipped SDK guide aligned with the two live desktop action catalogs."""

import ast
from importlib.resources import files
from pathlib import Path
import re

from jsonschema import Draft202012Validator
import pytest

from tests.contracts.workbench_api.test_sdk import Endpoint, _client
from transbridge import sdk as tb
from transbridge.application.mod_tasks import catalog as mod_actions
from transbridge.desktop_actions import catalog as workbench_actions


def _examples(guide):
    return re.findall(r"^~~~python\n(.*?)^~~~$", guide, flags=re.MULTILINE | re.DOTALL)


@pytest.fixture(scope="module")
def guide():
    return files("transbridge.resources").joinpath("codex", "API.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def actions():
    mods = mod_actions.describe()
    desktop = workbench_actions.describe()
    assert mods.keys().isdisjoint(desktop)
    return mods | desktop


def test_registered_actions_have_descriptions_and_closed_parameter_schemas(actions):
    assert len(actions) == 88
    for name, spec in actions.items():
        assert spec["description"].strip(), name
        assert isinstance(spec["write"], bool), name
        schema = spec["parameters"]
        Draft202012Validator.check_schema(schema)
        assert schema["type"] == "object" and schema["additionalProperties"] is False, name
        assert set(schema["required"]) <= schema["properties"].keys(), name


def test_shipped_guide_covers_available_actions_and_examples_parse(guide, actions):
    documented = set(re.findall(r"`([a-z_]+\.[a-z_]+)`", guide))
    assert actions.keys() <= documented

    examples = _examples(guide)
    assert examples
    for script in examples:
        for node in ast.walk(ast.parse(script)):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "run":
                assert ast.literal_eval(node.args[1]) in actions


def test_business_map_covers_the_desktop_and_mod_action_catalogs(actions):
    document = Path(__file__).resolve().parents[3] / "plans/workbench-python-api/coverage.md"
    mapped_actions, sdk_only = set(), set()
    for line in document.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        _, _, original, counterpart, _ = line.split("|")
        names = set(re.findall(r"`([a-z_]+)`", original))
        exclusive = original.strip() == "SDK 独有"
        if not names and not exclusive:
            continue
        operations = set(re.findall(r"`([a-z_]+\.[a-z_]+)`", counterpart)) - {"app.info"}
        assert operations or "`app." in counterpart, line
        if exclusive:
            sdk_only.update(operations)
        mapped_actions.update(operations)
    assert sdk_only == {
        "project.create",
        "project.open",
        "project.variants",
        "project.create_variant",
        "project.switch_variant",
    }
    assert mapped_actions == actions.keys()


@pytest.fixture(scope="module")
def examples(guide):
    # Load the actual functions, omitting top-level example calls to tb.connect().
    namespace = {}
    for script in _examples(guide):
        module = ast.parse(script)
        module.body = [node for node in module.body if isinstance(node, (ast.ImportFrom, ast.FunctionDef))]
        exec(compile(module, "API.md", "exec"), namespace)
    return namespace


@pytest.fixture(scope="module")
def show_issues(examples):
    return examples["show_issues"]


@pytest.mark.parametrize("save_current", [False, True])
def test_guide_opens_project_and_uses_new_target_for_next_action(examples, save_current):
    before = {"target_id": "old", "project_id": "first" if save_current else None, "dirty": save_current}
    opened = {"project_id": "second", "variant_id": "base", "knowledge_dir": "knowledge/project-22"}
    peer = Endpoint(
        ("hello", {}),
        ("context.snapshot", before),
        ("tasks.start", {"id": "navigate", "status": "completed", "result": opened}),
        ("context.snapshot", {**opened, "target_id": "new"}),
        ("tasks.start", {"id": "files", "status": "completed", "result": {"files": []}}),
    )
    with _client(peer) as app:
        state = app.context.snapshot()
        options = {"save_current": True} if save_current else {}
        current = examples["open_requested_project"](app, state, "second", **options)
        assert current.knowledge_dir == opened["knowledge_dir"]
        examples["run"](app.ops.tasks, "project.files", state=current)
    assert peer.requests[2]["params"] == {
        "action": "project.open",
        "params": {"project_id": "second", "save_current": save_current},
        "expected_target": "old",
    }
    assert peer.requests[-1]["params"]["expected_target"] == "new"


def test_guide_verifies_the_new_project_and_folder_before_continuing(examples):
    opened = {"project_id": "second", "variant_id": "base", "knowledge_dir": "knowledge/project-22"}
    peer = Endpoint(
        ("hello", {}),
        ("context.snapshot", {"target_id": "old"}),
        ("tasks.start", {"id": "navigate", "status": "completed", "result": opened}),
        ("context.snapshot", {**opened, "target_id": "new", "knowledge_dir": None}),
    )
    with _client(peer) as app, pytest.raises(RuntimeError, match="reference folder"):
        examples["open_requested_project"](app, app.context.snapshot(), "second")


def test_guide_never_retargets_or_retries_a_stale_translation(examples):
    peer = Endpoint(
        ("hello", {}),
        ("context.snapshot", {"target_id": "verified"}),
        ("tasks.start", {"id": "preview", "status": "completed", "result": {"matched": 1, "total": 2}}),
        ("tasks.start", tb.WorkbenchError("TARGET_CHANGED")),
    )
    with _client(peer) as app, pytest.raises(tb.WorkbenchError, match="TARGET_CHANGED"):
        examples["translate_dialogue"](app.ops.tasks, app.context.snapshot())
    preview, start = [request["params"] for request in peer.requests[-2:]]
    assert preview["action"] == "translation.preview"
    assert start["action"] == "translation.start"
    assert preview["expected_target"] == start["expected_target"] == "verified"
    assert preview["params"] == start["params"]


def _report(*identities, paged=False):
    capabilities = ["workbench.select"]
    if paged:
        capabilities.append("workbench.show_results")
    data = {
        "result_id": "review",
        "sources": [{"key": "file1"}],
        "rows": [{"identity": key} for key in identities],
        "next_offset": None,
    }
    return (
        ("hello", {"capabilities": capabilities, "limits": {"max_selection": 2}}),
        ("context.snapshot", {"view_revision": 5, "source_key": "file1", "target_id": "verified"}),
        ("tasks.start", {"id": "report", "status": "completed", "result": data}),
    )


def _scan(*identities):
    rows = [{"identity": key, "ref": f"ref-{key}"} for key in identities]
    return "entries.scan", {"rows": rows, "cursor": None}


@pytest.mark.parametrize("switched", [False, True])
def test_guide_selects_visible_findings_in_batches_and_preserves_filters(show_issues, switched, capsys):
    unavailable = [("workbench.show_results", tb.WorkbenchError("UNAVAILABLE"))] if switched else []
    peer = Endpoint(
        *_report("A", "B", "C", "D", paged=switched),
        _scan("A", "B", "C", "D", "E"),
        *unavailable,
        _scan("C", "A", "E", "B"),
        ("workbench.select", {"id": "first", "status": "completed", "view_revision": 12}),
        ("workbench.select", {"id": "next", "status": "completed", "view_revision": 13}),
    )
    with _client(peer) as app:
        assert show_issues(app, "review") == 3
    assert "filter hides 1 of 4" in capsys.readouterr().out
    assert peer.requests[-3]["params"]["scope"] == "filtered"
    assert [request["params"] for request in peer.requests[-2:]] == [
        {"refs": ["ref-C", "ref-A"], "mode": "replace", "expected_view": 5},
        {"refs": ["ref-B"], "mode": "add", "expected_view": 12},
    ]


@pytest.mark.parametrize("hidden", [False, True])
def test_guide_leaves_selection_untouched_without_visible_findings(show_issues, hidden, capsys):
    replies = (*_report("A"), _scan("A", "B"), _scan("B")) if hidden else _report()
    peer = Endpoint(*replies)
    with _client(peer) as app:
        assert show_issues(app, "review") == 0
    assert ("filter hides" in capsys.readouterr().out) is hidden


def test_guide_prefers_temporary_results_and_respects_user_navigation(show_issues):
    replies = (*_report("B", paged=True), _scan("A", "B"))
    completed = ("workbench.show_results", {"id": "view", "status": "completed", "count": 1})
    peer = Endpoint(*replies, completed)
    with _client(peer) as app:
        assert show_issues(app, "review") == 1
    assert peer.requests[-1]["params"]["refs"] == ["ref-B"]

    changed = ("workbench.show_results", tb.WorkbenchError("VIEW_CHANGED"))
    with _client(Endpoint(*replies, changed)) as app, pytest.raises(tb.WorkbenchError, match="VIEW_CHANGED"):
        show_issues(app, "review")
