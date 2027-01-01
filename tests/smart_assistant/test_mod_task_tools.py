# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Synthetic desktop actions exercising the actual assistant registration and guards."""

from types import SimpleNamespace

import pytest

from transbridge.application.assistant_requests.operation_confirmation import operation_confirmation
from transbridge.application.mod_tasks.catalog import actions
from transbridge.application.mod_tasks.types import TaskError
from transbridge.smart_assistant.card_approval import CardApproval
from transbridge.smart_assistant.mcp.adapter import MCPAdapter
from transbridge.smart_assistant.native_tools import build_native_tool_definitions
from transbridge.smart_assistant.prompts import build_system_prompt
from transbridge.smart_assistant.tool_registry import ToolRegistry
from transbridge.smart_assistant.tools import ExecutionContext, execute_with_guardrails, register_all
from transbridge.ui.tools.smart_assistant.operation_feedback import operation_feedback


@pytest.fixture(autouse=True)
def desktop_tools():
    register_all()


def _approved(ctx, tool, args):
    step = {"tool": tool, "args": args}
    card = CardApproval([step], "react", ctx)
    card.approve([step], ctx)
    assert card.bind(ctx, step)
    return execute_with_guardrails(ToolRegistry.get(tool), args, ctx)


def test_native_tool_directory_and_help_load_all_desktop_actions_without_exposing_mcp():
    available = {tool.name: tool for tool in build_native_tool_definitions("nexus,fomod,mod_tasks")}
    adapter = MCPAdapter(ctx=SimpleNamespace(), config={"write_tool_policy": "allow"})
    exposed = {tool["name"] for tool in adapter.list_tools()}
    prompt = build_system_prompt()
    assert "Direct users to the desktop Nexus" not in prompt
    assert "nexus_status" not in available
    assert {"get_nexus_status", "mod_task_cancel", "mod_task_status"} <= available.keys()
    for action, contract in actions().items():
        if action.startswith("archive.") or action == "nexus.status":
            continue
        name = action.replace(".", "_")
        spec = ToolRegistry.get(name)
        assert spec.desktop_only and spec.available and spec.is_long_running
        assert available[name].input_schema["additionalProperties"] is False
        assert set(available[name].input_schema.get("required", ())) == set(contract.required)
        assert available[name].input_schema["properties"].keys() == contract.properties.keys()
        assert spec.input_paths == contract.inputs and spec.output_paths == contract.outputs
        assert (spec.permission != "read") == contract.write
        assert name in prompt and name not in exposed
        assert adapter.call_tool(name, {})["isError"]
    assert "fomod_review" in available["fomod_analyze"].description
    release_args = available["nexus_preview_release"].input_schema["properties"]
    assert "nexus_package" in release_args["package_task_id"]["description"]


@pytest.mark.parametrize("name", ["nexus_publish", "nexus_migrate", "fomod_translate", "nexus_preview_package"])
def test_automatic_mode_never_approves_paths_or_release(name):
    spec = ToolRegistry.get(name)
    policy = operation_confirmation(name, {}, spec)
    assert policy.needs_card(automatic=True, plan=False) and policy.needs_card(automatic=True, plan=True)
    result = execute_with_guardrails(spec, {}, ExecutionContext())
    assert result.error_code == "CONFIRMATION_REQUIRED"


def test_previewing_a_generated_package_does_not_prompt_for_a_local_path():
    spec = ToolRegistry.get("nexus_preview_release")
    task = operation_confirmation(spec.name, {"package_task_id": "job"}, spec)
    archive = operation_confirmation(spec.name, {"archive_path": "package.zip"}, spec)
    for automatic in (True, False):
        assert not task.needs_card(automatic=automatic, plan=False)
        assert archive.needs_card(automatic=automatic, plan=False)


@pytest.mark.parametrize(
    ("status", "published", "success", "partial", "code"),
    [
        ("done", True, True, False, None),
        ("partial", True, True, True, None),
        ("unknown", False, False, False, "NEXUS_RELEASE_UNVERIFIED"),
        ("cancelled", False, False, False, "TASK_CANCELLED"),
        ("failed", False, False, False, "NEXUS_RELEASE_FAILED"),
        ("scope_changed", False, False, False, "TASK_SCOPE_CHANGED"),
    ],
)
def test_release_result_uses_real_remote_state_and_consumes_one_approval(status, published, success, partial, code):
    record = {"status": status, "published": published, "release_id": "release-1"}

    def submit(ctx, action, args):
        assert action == "nexus.publish" and args["preview_task_id"] == "preview"
        return {"id": "job", "action": action, "status": "completed", "result": record}

    ctx = ExecutionContext(SimpleNamespace(mod_tasks=SimpleNamespace(assistant=submit)))
    args = {"preview_task_id": "preview", "confirmed": True}
    result = _approved(ctx, "nexus_publish", args)
    assert result.success == success and result.partial == partial and result.error_code == code
    assert result.data["result"] == record
    expected = {"partial": "partial", "cancelled": "cancelled", "unknown": "unknown", "scope_changed": "unknown"}
    assert operation_feedback(result)[0] == expected.get(status, "")
    replay = execute_with_guardrails(ToolRegistry.get("nexus_publish"), args, ctx)
    assert replay.error_code == "CONFIRMATION_REQUIRED"


def test_task_controls_do_not_follow_other_sessions_or_claim_a_cancellation_was_completed():
    def submit(ctx, action, params):
        if params["id"] != "ours":
            raise TaskError("TASK_NOT_FOUND", "当前会话找不到这项任务。")
        return {"status": "running", "action": "nexus.download", "id": params["id"]}

    ctx = ExecutionContext(SimpleNamespace(mod_tasks=SimpleNamespace(assistant=submit)))
    for name in ("mod_task_status", "mod_task_cancel"):
        spec = ToolRegistry.get(name)
        assert execute_with_guardrails(spec, {"id": "other"}, ctx).error_code == "TASK_NOT_FOUND"
        result = execute_with_guardrails(spec, {"id": "ours"}, ctx)
        assert result.success and result.data["status"] == "running"
        assert "已取消" not in result.message


def test_unexpected_error_is_safe_for_model_and_log(caplog):
    def submit(*_):
        raise OSError("private.example/?key=sensitive")

    ctx = ExecutionContext(SimpleNamespace(mod_tasks=SimpleNamespace(assistant=submit)))
    result = execute_with_guardrails(ToolRegistry.get("nexus_check"), {}, ctx)
    assert not result.success and "sensitive" not in caplog.text + result.to_observation("nexus_check")
