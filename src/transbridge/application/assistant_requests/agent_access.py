# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reauthorize delegated material at each read, receipt replay and model projection."""

import json

from transbridge.application.assistant_agents.capabilities import READ_AGENT

from .models import ExecutionDispatch, RequestError


def _denied():
    return RequestError("REQUEST_SCOPE_MISMATCH", "调查材料的归属或权限已变化，请核对请求及选区。")


def require_agent_access(service, context, request_id, run_id, *, state=None) -> ExecutionDispatch:
    if not context.session_id or not run_id:
        raise _denied()
    if state is None:
        state = service.state(context)
    elif any(entry["request_id"] == request_id for entry in state.get("request_archives", ())):
        from .archival import hydrate_request_state

        state = hydrate_request_state(state, context.session_id, service.transcript_store)
    requests = service.requests(state)
    matches = [(r, d) for r in requests for d in r.dispatches if d.run_id == run_id]
    if len(matches) != 1 or state.get("session_tombstone"):
        raise _denied()
    request, dispatch = matches[0]
    execution = dispatch.execution
    grant = dispatch.delegation
    authorize = getattr(getattr(service, "agent_runtime", None), "authorized", None)
    if (
        grant is None
        or request.request_id != request_id
        or request.session_id != context.session_id
        or execution.session_id != request.session_id
        or execution.request_id != request_id
        or execution.request_revision != request.revision
        or execution.dispatch_id != dispatch.dispatch_id
        or not execution.item_ids
        or not set(execution.item_ids).issubset(item.item_id for item in request.items)
        or (dispatch.status == "running" and grant.lease_epoch != request.lease_epoch)
        or any(context.to_dict().get(key) != value for key, value in request.scope)
        or not callable(authorize)
    ):
        raise _denied()
    try:
        permitted = authorize(context, request, dispatch)
    except (ValueError, PermissionError, LookupError) as exc:
        raise _denied() from exc
    if not permitted:
        raise _denied()
    return dispatch


def require_result_access(service, context, request_id, run_id, *, state):
    """Only derived edit pages and their history may use the restricted follow-up grant."""
    from .agent_edit_sources import edit_sources

    request = next((r for r in service.requests(state) if r.request_id == request_id), None)
    if request and request.agent_edit_sources:
        if any(entry["request_id"] == request.related_to for entry in state.get("request_archives", ())):
            from .archival import hydrate_request_state

            state = hydrate_request_state(state, context.session_id, service.transcript_store)
        for dispatch in edit_sources(service, context, request, state):
            if dispatch.run_id == run_id:
                return dispatch
        raise _denied()
    return require_agent_access(service, context, request_id, run_id, state=state)


def _source(context, dispatch):
    return {
        "owner_id": context.owner_id,
        "session_id": context.session_id,
        "project_id": context.project_id,
        "variant_id": context.variant_id,
        "request_id": dispatch.execution.request_id,
        "revision": dispatch.execution.request_revision,
        "dispatch_id": dispatch.dispatch_id,
        "job_id": dispatch.job_id,
        "run_id": dispatch.run_id,
        "scope_ref": dispatch.delegation.scope_ref,
        "lease_epoch": dispatch.delegation.lease_epoch,
        "tools": list(dispatch.delegation.tools),
        "skills": list(dispatch.delegation.skills),
    }


def is_agent_page(record):
    if record.get("agent_page"):
        return True
    if record.get("role") != "tool" or record.get("is_error"):
        return False
    if record.get("name") in {"read_request_state", "report_answer_coverage"}:
        try:
            data = json.loads(record.get("content", ""))
        except (ValueError, TypeError):
            return False
        return isinstance(data, dict) and (
            (data.get("section") == "agents" and data.get("total_chars") != len("[]"))
            or bool(data.get("investigations"))
        )
    return record.get("name") == READ_AGENT


def require_page_access(service, context, request_id, state, record):
    identity = record["message_id"]
    sources = state.get("agent_page_sources", {}).get(identity)
    if sources is None and not is_agent_page(record):
        return None
    if (
        not isinstance(sources, list)
        or not sources
        or state.get("result_owners", {}).get(identity) != request_id
        or state.get("message_owners", {}).get(identity) != request_id
    ):
        raise _denied()
    for source in sources:
        if not isinstance(source, dict):
            raise _denied()
        dispatch = require_result_access(service, context, request_id, source.get("run_id"), state=state)
        if _source(context, dispatch) != source:
            raise _denied()
    return sources


def bind_page_sources(service, context, request, state, receipt, value, history):
    """Keep provenance outside the public tool content. Derived pages inherit the original grants."""
    if receipt.get("is_error"):
        return
    name = receipt["name"]
    if name == "read_request_result":
        source_id = value.get("message_id")
        original = next((m for m in history if m["message_id"] == source_id), None)
        if original is None:
            raise _denied()
        sources = require_page_access(service, context, request.request_id, state, original)
    else:
        if name == READ_AGENT:
            runs = [value.get("run_id")]
        elif name == "report_answer_coverage" and isinstance(value, dict):
            runs = [row.get("run_id") for row in value.get("investigations", ())]
        elif name == "read_request_state" and isinstance(value, dict) and value.get("section") == "agents":
            runs = [
                d.run_id
                for d in request.dispatches
                if d.delegation and d.execution.request_revision == request.revision
            ]
        else:
            return
        sources = [
            _source(context, require_result_access(service, context, request.request_id, run, state=state))
            for run in runs
        ]
    if sources:
        state.setdefault("agent_page_sources", {})[receipt["message_id"]] = sources
        receipt["agent_page"] = True
