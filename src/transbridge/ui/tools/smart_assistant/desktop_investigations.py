# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Authorize the selection saved with each request before advertising desktop tools."""

from transbridge.application.assistant_agents.capabilities import AGENT_CONTROLS, CANCEL_AGENT, READ_AGENT
from transbridge.application.assistant_requests.agent_edit_sources import bound_edit_item
from transbridge.application.assistant_requests.scheduler import next_execution_item, ready_item_ids


def capture_project(binding):
    """Capture GUI-owned references on the GUI thread. Readers are prepared on the worker."""
    runtime = getattr(binding.service, "agent_runtime", None)
    if not getattr(runtime, "desktop", False):
        return None
    if not binding.context.project_id or not binding.context.variant_id:
        return None
    from transbridge.smart_assistant.desktop_agent_projects import capture_desktop_project

    return capture_desktop_project(binding.facade.context)


def _investigated(request):
    return any(d.delegation and d.execution.request_revision == request.revision for d in request.dispatches)


def desktop_edit_tools(runtime, context, request, tools):
    """Offer just the confirmed edit, never the entire editor namespace or a sibling item's tools."""
    if "edit_translation" in tools or not getattr(runtime, "desktop", False) or not runtime.edits_enabled:
        return tools
    if not runtime.projects.has_binding(context, request):
        return tools
    item = next_execution_item(request, ready_item_ids(request))
    if item is not None and (
        bound_edit_item(request) == item.item_id
        or any(
            d.delegation
            and d.delegation.result_ref
            and d.status in {"completed", "partial"}
            and d.execution.request_revision == request.revision
            and item.item_id in d.execution.item_ids
            for d in request.dispatches
        )
    ):
        return (*tools, "edit_translation")
    return tools


def restore_projects(service, context, state, project):
    if project is None:
        return
    from transbridge.smart_assistant.desktop_agent_projects import prepare_desktop_project

    for request in service.requests(state):
        if _investigated(request) or request.agent_edit_sources:
            prepare_desktop_project(service.agent_runtime, context, request, project, state=state)


def desktop_tools(runtime, context, state, requests, project, tools):
    """Limit every foreground lease independently, even when two requests have the same project."""
    from transbridge.smart_assistant.desktop_agent_projects import prepare_desktop_project

    ordinary = tuple(name for name in tools if name not in AGENT_CONTROLS)
    with_history = (*ordinary, READ_AGENT, CANCEL_AGENT)
    overrides = {}
    for request in requests:
        if not ready_item_ids(request):
            continue
        if _investigated(request):
            overrides[request.request_id] = with_history
        if (
            runtime.enabled
            and project is not None
            and prepare_desktop_project(runtime, context, request, project, state=state)
        ):
            overrides[request.request_id] = desktop_edit_tools(runtime, context, request, tools)
    return ordinary, overrides
