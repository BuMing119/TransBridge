# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bind optional project readers to the same runtime and outbound limit as the assistant."""

from transbridge.application.assistant_requests.agent_projects import AgentProjects
from transbridge.persistence.project_store.format import ProjectStoreError
from transbridge.smart_assistant.agents.agent_runtime import AgentRuntime
from transbridge.smart_assistant.request_scope import apply_captured_scope, capture_agent_scope
from transbridge.smart_assistant.tools.types import ExecutionContext


def capture_project_scope(context, request, ingress, workbench, *, terminology, plugin_id):
    """Capture only the selection saved with this project request."""
    if getattr(workbench, "active_version_identity", None) != (context.project_id, context.variant_id):
        raise PermissionError("读取器不属于当前授权的工程版本")
    execution = ExecutionContext(app_context=workbench, request_context=context)
    try:
        apply_captured_scope(request, ingress, execution, workbench=True)
    except (OSError, ProjectStoreError) as exc:
        raise ValueError("原调查工程版本或词条已不可读取") from exc
    if terminology is not None and plugin_id is None:
        from transbridge.ai_translator.project_terminology_adapter import plugin_id_from_entry

        plugins = {plugin_id_from_entry(entry) for entry in vars(execution).get("selected_entries", ())}
        if len(plugins) == 1:
            plugin_id = plugins.pop()
    return capture_agent_scope(execution, terminology=terminology, plugin_id=plugin_id)


def bind_agent_runtime(use_cases, requests, tasks) -> AgentProjects | None:
    options = dict(use_cases.resolve("assistant_agent_resources"))
    if options.get("desktop_catalog") is not None and options.get("models") is not None:
        raise ValueError("桌面子任务仅使用共享模型预设，不能另设模型目录。")
    projects = None
    if options.pop("projects_enabled", False) is True:
        if {"scope_for", "grants_for"}.intersection(options) or "assistant_agent_projects" in use_cases.names():
            raise ValueError("多工程调查不能混用其他授权或读取入口")
        projects = AgentProjects(requests, tasks, capture_project_scope)
        options.update(scope_for=projects.scope_for, grants_for=projects.grants_for)
        use_cases.register("assistant_agent_projects", projects)
    requests.agent_runtime = AgentRuntime(requests, tasks, **options)
    requests.agent_runtime.projects = projects
    return projects
