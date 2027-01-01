# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Authorization of FOMOD archives and explicitly selected Nexus package files."""

from copy import deepcopy
from pathlib import Path

import pytest

from transbridge.application.assistant_requests.models import RequestError
from transbridge.application.contracts import RequestContext
from transbridge.smart_assistant.card_approval import CardApproval
from transbridge.smart_assistant.guardrails.input_validator import InputValidationGuard
from transbridge.smart_assistant.tool_registry import ToolRegistry
from transbridge.smart_assistant.tools import ExecutionContext, register_all
from transbridge.smart_assistant.tools.mod_task_paths import authorize_task_paths


@pytest.fixture(scope="module", autouse=True)
def desktop_tools():
    register_all()


def _validate(tool, args, context):
    return InputValidationGuard().before_execute({"tool": tool, "args": args}, context)


def test_fomod_inputs_must_exist_but_nested_output_can_be_created(tmp_path):
    grant = tmp_path / "workspace"
    grant.mkdir()
    (grant / "new.zip").touch()
    context = ExecutionContext(request_context=RequestContext("assistant", authorized_roots=(str(grant),)))
    args = {"new_archive": "new.zip", "output_archive": "build/zh.zip"}
    name = "fomod_translate"
    decision = _validate(name, args, context)
    assert decision.allowed and decision.modified_args is None
    assert authorize_task_paths(ToolRegistry.get(name), args, context) == {
        "new_archive": str(grant / "new.zip"),
        "output_archive": str(grant / "build" / "zh.zip"),
    }
    assert args == {"new_archive": "new.zip", "output_archive": "build/zh.zip"}
    assert not (grant / "build").exists()
    assert _validate(name, {**args, "old_original_archive": "missing.zip"}, context).code == "PATH_NOT_FOUND"
    outside = {**args, "output_archive": "../zh.zip"}
    context.confirmed_task_paths = (name, outside)
    assert _validate(name, outside, context).code == "PATH_OUTSIDE_GRANT"


def test_package_checks_every_file_against_existing_grants(tmp_path):
    grant = tmp_path / "Data"
    grant.mkdir()
    plugin = grant / "demo.esp"
    plugin.touch()
    outside = tmp_path / "private.esp"
    outside.touch()
    context = ExecutionContext(request_context=RequestContext("assistant", authorized_roots=(str(grant),)))
    args = {"paths": [str(plugin), str(outside)]}
    name = "nexus_preview_package"
    assert _validate(name, args, context).code == "PATH_OUTSIDE_GRANT"
    with pytest.raises(RequestError, match="PATH_OUTSIDE_GRANT"):
        authorize_task_paths(ToolRegistry.get(name), args, context)


def test_desktop_card_only_approves_the_exact_selection_and_operation(tmp_path):
    name = "nexus_preview_package"
    paths = [tmp_path / "a.esp", tmp_path / "b.esp", tmp_path / "other.esp"]
    for path in paths:
        path.touch()
    context = ExecutionContext()
    args = {"paths": [str(paths[0]), str(paths[1])]}
    assert _validate(name, args, context).code == "PATH_GRANT_REQUIRED"
    context.confirmed_task_paths = ("other_tool", deepcopy(args))
    assert _validate(name, args, context).code == "PATH_GRANT_REQUIRED"
    step = {"tool": name, "args": args}
    card = CardApproval([step], "react", context)
    card.approve([step], context)
    assert card.bind(context, step)
    assert _validate(name, args, context).allowed
    assert authorize_task_paths(ToolRegistry.get(name), args, context) == args
    args["paths"][1] = str(paths[2])
    assert _validate(name, args, context).code == "PATH_GRANT_REQUIRED"


def test_desktop_output_requires_a_confirmed_absolute_path(tmp_path):
    name = "nexus_package"
    context = ExecutionContext()
    args = {"preview_task_id": "preview", "output_path": str(tmp_path / "zh.zip")}
    assert _validate(name, args, context).code == "PATH_GRANT_REQUIRED"
    context.confirmed_task_paths = (name, deepcopy(args))
    assert _validate(name, args, context).allowed
    assert _validate(name, {**args, "overwrite": True}, context).code == "PATH_GRANT_REQUIRED"
    for path in ("relative.zip", str(tmp_path / ".." / "other.zip")):
        args["output_path"] = path
        context.confirmed_task_paths = (name, deepcopy(args))
        assert _validate(name, args, context).code == "PATH_UNSAFE"


def test_existing_package_release_preview_does_not_need_a_file_grant():
    args = {"page_id": 42, "name": "Demo", "version": "1.0", "package_task_id": "existing"}
    assert _validate("nexus_preview_release", args, ExecutionContext()).allowed


def test_recheck_rejects_directory_changed_to_a_junction_after_input_validation(tmp_path, monkeypatch):
    source = tmp_path / "new.zip"
    source.touch()
    name = "fomod_analyze"
    args = {"new_archive": str(source)}
    context = ExecutionContext()
    context.confirmed_task_paths = (name, deepcopy(args))
    assert _validate(name, args, context).allowed
    monkeypatch.setattr(Path, "is_junction", lambda path: path == source.parent)
    with pytest.raises(RequestError, match="PATH_LINK"):
        authorize_task_paths(ToolRegistry.get(name), args, context)
