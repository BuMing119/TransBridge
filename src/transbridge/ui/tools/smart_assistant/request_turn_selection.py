# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Select and persist a foreground turn without waiting on storage in Qt."""

from transbridge.application.assistant_context.admission import available_requests
from transbridge.application.assistant_requests.turns import accept_turn
from transbridge.smart_assistant.context_runtime import configuration_digest
from transbridge.smart_assistant.native_tools import build_native_tool_definitions

from .desktop_investigations import capture_project, desktop_tools
from .session_execution_access import execution_allowed


def select_next(binding):
    if binding.session_loading.preview or not execution_allowed(binding.facade):
        return
    context, generation = binding.context, binding._turn_generation
    cfg = configuration_digest(getattr(binding.facade._orchestrator, "_cached_llm_config", None))
    agents = getattr(binding.service, "agent_runtime", None)
    project = capture_project(binding)
    tools = build_native_tool_definitions(
        binding.facade._conversation.get_loaded_tool_namespaces(),
        request_stage="execution",
        delegation=bool(agents and agents.enabled),
        agent_runtime=agents,
    )
    priority = binding.priority.snapshot

    def current_scope():
        return (
            not binding._closed
            and binding.context == context
            and generation == binding._turn_generation
            and binding._active
            and not binding._user_stopped
            and not binding.session_loading.preview
            and execution_allowed(binding.facade)
        )

    def select():
        if not current_scope():
            return None, None
        router = getattr(binding.service, "request_task_events", None)
        if router is not None:
            router.retry_pending(context.session_id)
        if agents is not None:
            agents.retry_pending(context.session_id)
        batch = binding.service.prepare_batch(context)
        if batch is not None:
            return batch, binding.service.scheduler.acquire_routing(
                context.session_id, binding.view_id, model_binding=getattr(batch, "model_binding", None)
            )
        state = binding.service.state(context)
        requests = available_requests(state, binding.service.requests(state), cfg)
        allowed = tuple(tool.name for tool in tools)
        tools_by_request = None
        if getattr(agents, "desktop", False):
            allowed, tools_by_request = desktop_tools(agents, context, state, requests, project, allowed)
        elif (
            agents is not None
            and not agents.enabled
            and any(dispatch.delegation for request in requests for dispatch in request.dispatches)
        ):
            from transbridge.application.assistant_agents.capabilities import CANCEL_AGENT, READ_AGENT

            allowed = (*allowed, READ_AGENT, CANCEL_AGENT)
        if agents and agents.enabled and getattr(agents, "edits_enabled", False):
            from transbridge.application.assistant_requests.agent_findings import pending_choices

            requests = tuple(pending_choices(binding.service, context, request) for request in requests)
        selection = binding.service.scheduler.select_next_turn(
            context.session_id,
            binding.view_id,
            requests,
            priority_request_ids=priority.request_ids,
            allowed_tools=allowed,
            tools_by_request=tools_by_request,
        )
        if selection is not None:
            if not current_scope():
                binding.service.scheduler.release(selection.admission)
                return None, None
            accept_turn(binding.service, context, selection)
        return None, selection.admission if selection is not None else None

    def received(result):
        batch, admission = result
        if not current_scope():
            if admission is not None:
                binding.background.submit(lambda: binding.service.scheduler.release(admission), wake=True)
            return
        if admission is None:
            binding.refresh()
            return
        binding.batch, binding.admission = batch, admission
        if batch is None:
            binding.priority.consume(priority)
            binding._set_gate()
        binding.facade._controller.handle_round_interrupted()
        binding.facade._controller.handle_user_message("")
        binding.refresh()

    # Always deliver selection: a switched view must release an acquired lease.
    binding.background.submit(select, received)
