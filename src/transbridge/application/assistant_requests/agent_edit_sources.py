# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bind a new edit item to named, completed checks without transferring their permissions."""

import re

from transbridge.application.assistant_agents.projects import ProjectRequest

from .agent_intent import available_checks
from .models import ItemKind, RequestError, RequestStatus, same_account

_EDIT = re.compile(
    r"(?:请|麻烦)?(?:帮我)?(?:只|仅)?(?:修改|改|应用|采纳|采用|按建议修改|按建议改)(?P<name>.+?)"
    r"|(?:请)?(?:只|仅)?按(?P<by>.+?)(?:修改|改)"
    r"|(?P<subject>.+?)(?:直接|按建议|全部|都)?(?:修改|改|应用|采纳)"
    r"|(?:please )?(?:apply|edit|change) (?:only )?(?P<english>.+?)(?: only)?",
    re.IGNORECASE,
)
_SKIP = re.compile(r"(.+?)(?:先|暂时)?(?:别|不要|不)(?:修改|改|动|应用|采纳)")
_ALL = {"全部", "所有", "全部建议", "所有建议", "全部修改建议", "all", "all suggestions"}


def _intent(text):
    parts = re.split("[，,。；;]", text.strip().rstrip("。！!."))
    excluded = [m[1] for part in parts if (m := _SKIP.fullmatch(part.strip()))]
    actions = [part.strip() for part in parts if not _SKIP.fullmatch(part.strip())]
    if len(actions) != 1 or re.search(r"""[?？"“”‘’「」『』]|不要|不必|如果|别改|不改|举例|例如""", actions[0]):
        return ""
    match = _EDIT.fullmatch(actions[0])
    if not match:
        return ""
    name = next(group for group in match.groups() if group).strip().casefold()
    if excluded and (name in _ALL or any(label in name or name in label for label in excluded)):
        return ""
    return name


def _sources(request, name):
    """Match only the named check. Never interpret a partial target as 'all'."""
    if not name or request.status != RequestStatus.COMPLETED or request.unsettled:
        return ()
    result = []
    name = name.removeprefix(request.goal.casefold() + "的")
    label = name.removesuffix("建议").removesuffix("的").removesuffix(" suggestions")
    for _, dispatch, _ in available_checks((request,), {}):
        goal = dispatch.delegation.goal.strip().casefold()
        separate = re.split(r"[、，,和与及/]| and ", goal)
        if name in _ALL or name == goal or (len(label) >= 2 and label in goal and len(separate) == 1):
            result.append((dispatch.run_id, dispatch.last_sequence))
    return tuple(result)


def resolve_edit_intent(created, parent, requests, batch, source, span):
    """Return the precise checks or a question. Neither a model goal nor a supplied run ID grants access."""
    edits = [i for i in created.items if i.kind == ItemKind.EXECUTION]
    if not edits:
        return (), ""
    name = _intent(source.text)
    scoped = [
        r
        for r in requests
        if r.session_id == created.session_id
        and r.scope == created.scope
        and same_account(r.model_binding, created.model_binding)
    ]
    matches = {r.request_id: sources for r in scoped if (sources := _sources(r, name))}
    if not matches and (parent is None or not any(d.delegation for d in parent.dispatches)):
        return (), ""
    if len(matches) > 1:
        labels = list(dict.fromkeys(r.goal for r in scoped if r.request_id in matches))
        return (), "请说明要采用哪项检查的建议，" + "、".join(labels[:6]) + "。"
    if parent is None or parent.request_id not in matches:
        return (), "请说明要修改哪项检查中的建议。"
    sources = matches[parent.request_id]
    if (
        len(edits) != 1
        or tuple(span) != (0, len(source.text))
        or sum(d["message_id"] == source.message_id for d in batch.proposal.directives) != 1
        or (name.removeprefix(parent.goal.casefold() + "的") not in _ALL and len(sources) != 1)
    ):
        return (), "请单独说明要修改的检查和建议。"
    return sources, ""


def bound_edit_item(request):
    """An amendment or a second execution item cannot inherit the original edit authority."""
    if not request.agent_edit_sources or request.revision != 1:
        return None
    edits = [i.item_id for i in request.items if i.kind == ItemKind.EXECUTION]
    return edits[0] if len(edits) == 1 else None


def edit_key(key):
    """Match the exact workbench ID, including original text for otherwise ambiguous keys."""
    return key.serialize() if key.original is not None else key.local_key


def edit_sources(service, context, request, state):
    """Resolve the saved source revisions. Both request grants must still be live."""
    from .agent_access import require_agent_access

    if not request.agent_edit_sources:
        return ()
    parent = next((r for r in service.requests(state) if r.request_id == request.related_to), None)
    source = next((i for i in state.get("ingress", ()) if i["message_id"] == request.source_message_ids[0]), None)
    if (
        not bound_edit_item(request)
        or parent is None
        or source is None
        or source.get("status") != "applied"
        or any(source.get("context", {}).get(k) != v for k, v in request.scope)
        or _sources(parent, _intent(source["text"])) != request.agent_edit_sources
        or not same_account(parent.model_binding, request.model_binding)
        or request.scope != parent.scope
        or request.session_id != parent.session_id
        or not getattr(getattr(service, "agent_runtime", None), "edits_enabled", False)
    ):
        raise RequestError("REQUEST_SCOPE_MISMATCH", "原检查或修改范围已变化，请重新核对。")
    runtime = service.agent_runtime
    try:
        ProjectRequest.from_request(context, request)
        ProjectRequest.from_request(context, parent)
        scope = runtime.scope_for(context, request)
        scope.require_current()
        selected = source.get("selection", {}).get("selected_entry_ids")
        if not selected or {edit_key(key) for key in scope.keys or ()} != set(selected):
            raise PermissionError("提交时的选区已变化")
        grants = runtime.grants_for(context, request)
        sources = []
        for run, version in request.agent_edit_sources:
            record = require_agent_access(service, context, parent.request_id, run, state=state)
            if (
                record.last_sequence != version
                or record.status not in {"completed", "partial"}
                or not record.delegation.result_ref
                or not set(record.delegation.tools).issubset(grants)
            ):
                raise PermissionError("检查结果或权限已变化")
            sources.append(record)
        return tuple(sources)
    except (PermissionError, ValueError, LookupError) as exc:
        raise RequestError("REQUEST_SCOPE_MISMATCH", "原检查建议不可用，请核对选区和权限。") from exc
