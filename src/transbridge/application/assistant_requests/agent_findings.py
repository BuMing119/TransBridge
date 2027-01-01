# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Review immutable investigation results and persist user choices, never edit a project."""

from dataclasses import dataclass, replace
from itertools import batched

from transbridge.application.assistant_agents.findings import Suggestion, aggregate_suggestions, extract_suggestion
from transbridge.application.assistant_feedback import Failure, classify_failure, failure_text

from .agent_edit_sources import bound_edit_item, edit_sources
from .agent_results import verified_material
from .models import ItemKind, ItemStatus, RequestError, RequestStatus


@dataclass(frozen=True, slots=True)
class AgentFindings:
    suggestions: tuple[Suggestion, ...] = ()
    gaps: tuple[str, ...] = ()
    coverage: tuple[dict, ...] = ()
    executable: bool = False
    selected_refs: tuple[dict, ...] = ()
    blocked_items: tuple[str, ...] = ()


def _request(service, context, state, request_id):
    request = next((r for r in service.requests(state) if r.request_id == request_id), None)
    if (
        request is None
        or request.session_id != context.session_id
        or state.get("session_tombstone")
        or any(context.to_dict().get(key) != value for key, value in request.scope)
    ):
        raise RequestError("REQUEST_SCOPE_MISMATCH", "调查审查请求不属于当前会话或工程")
    return request


def _execution_ids(request):
    if request.status != RequestStatus.OPEN or request.pause_reasons:
        return set()
    return {
        item.item_id
        for item in request.items
        if item.kind == ItemKind.EXECUTION
        and item.status in {ItemStatus.PENDING, ItemStatus.RUNNING, ItemStatus.WAITING}
        and set(item.waiting_reasons) <= {"approval", "approval_revalidation", "confirmation"}
    }


def _valid_ref(ref):
    return (
        isinstance(ref, dict)
        and set(ref) == {"run_id", "version", "index"}
        and isinstance(ref["run_id"], str)
        and bool(ref["run_id"])
        and type(ref["version"]) is int
        and ref["version"] >= 0
        and type(ref["index"]) is int
        and ref["index"] >= 0
    )


def selected_refs(request, state) -> tuple[dict, ...]:
    """Opaque references only. Consumers must still authorize material at the point of use."""
    record = state.get("agent_choices", {}).get(request.request_id)
    if (
        not isinstance(record, dict)
        or record.get("revision") != request.revision
        or not isinstance(record.get("refs"), (tuple, list))
        or state.get("session_tombstone")
    ):
        return ()
    active = _execution_ids(request)
    versions = {
        d.run_id: d.last_sequence
        for d in request.dispatches
        if d.delegation
        and d.delegation.result_ref
        and d.status in {"completed", "partial"}
        and d.execution.request_id == request.request_id
        and d.execution.session_id == request.session_id
        and d.execution.request_revision == request.revision
        and active.intersection(d.execution.item_ids)
    }
    if bound_edit_item(request) in active:
        versions.update(request.agent_edit_sources)
    return tuple(
        dict(ref)
        for ref in record["refs"]
        if _valid_ref(ref)
        and versions.get(ref["run_id"]) == ref["version"]
        and ref["index"] < state.get("agent_results", {}).get(ref["run_id"], {}).get("count", 0)
    )


def _require_selected(suggestion, selected):
    if suggestion.conflict and not any(r in selected for r in suggestion.refs):
        raise RequestError("REQUEST_STATE_CHANGED", "存在分歧，请用户先在审查界面选择建议")


def require_choice(request, state, suggestion: Suggestion) -> None:
    """Recheck a previously resolved choice without loading the report inside the edit command."""
    _require_selected(suggestion, selected_refs(request, state))


def _read_material(material, dispatch, candidates, coverage, gaps):
    goal = dispatch.delegation.goal
    counts = material.get("coverage") or {}
    coverage.append({
        "run_id": dispatch.run_id,
        "request_id": dispatch.execution.request_id,
        "version": dispatch.last_sequence,
        "status": dispatch.status,
        "finding_count": len(material["findings"]),
        "goal": goal,
        "total": counts.get("total"),
        "complete": counts.get("complete", 0),
        "partial": counts.get("partial", 0),
        "unread": counts.get("unread"),
        "reason": counts.get("reason", ""),
    })
    if dispatch.status not in {"completed", "partial"}:
        reason = Failure.CANCELLED if dispatch.status == "cancelled" else material.get("failure")
        gaps.append(f"{goal}：{failure_text(reason)}")
        return
    if dispatch.status == "partial":
        gaps.append(f"{goal}：只完成了部分检查，请核对已检查的范围。")
    for index in range(len(material["findings"])):
        try:
            candidate = extract_suggestion(
                material, index=index, version=dispatch.last_sequence, item_ids=dispatch.execution.item_ids
            )
        except ValueError:
            gaps.append(f"{goal}：第 {index + 1} 条建议缺少有效依据，无法采用。")
            continue
        if candidate is not None:
            candidates.append(candidate)


def _current_entries(scope, suggestions):
    keys = dict.fromkeys(
        s.entry_key for s in suggestions if (s.source_id, s.version) == (scope.source_id, scope.version)
    )
    return {snapshot.entry_key: snapshot for group in batched(keys, 200) for snapshot in scope.read(group)}


def _review(service, context, request, state) -> AgentFindings:
    candidates, gaps, coverage = [], [], []
    blocked_items = set()
    try:
        sources = edit_sources(service, context, request, state)
    except RequestError:
        return AgentFindings(gaps=("原检查建议不可用，请核对选区和权限。",))
    edits = tuple(i.item_id for i in request.items if i.kind == ItemKind.EXECUTION)
    for dispatch in sources or request.dispatches:
        if not dispatch.delegation or (not sources and dispatch.execution.request_revision != request.revision):
            continue
        if dispatch.status == "running":
            gaps.append(f"{dispatch.delegation.goal}：正在检查。")
            blocked_items.update(dispatch.execution.item_ids)
            continue
        if not dispatch.delegation.result_ref and dispatch.status in {"interrupted", "cancelled", "failed"}:
            # A stopped run never published findings. A separate, explicitly
            # resumed investigation can still produce usable evidence.
            status = "已停止" if dispatch.status == "cancelled" else "未完成"
            gaps.append(f"{dispatch.delegation.goal}：检查{status}，没有可用建议。")
            continue
        try:
            owner = request.related_to if sources else request.request_id
            material = verified_material(service, context, owner, dispatch.run_id, dispatch.last_sequence)
        except RequestError as exc:
            gaps.append(f"{dispatch.delegation.goal}：{failure_text(classify_failure(exc))}")
            blocked_items.update(edits if sources else dispatch.execution.item_ids)
            continue
        _read_material(material, dispatch, candidates, coverage, gaps)

    if not candidates:
        return AgentFindings(gaps=tuple(gaps), coverage=tuple(coverage))
    runtime = service.agent_runtime
    suggestions = aggregate_suggestions(candidates)
    try:
        scope = runtime.scope_for(context, request)
        scope.require_current()
        if sources:
            original = next(r for r in service.requests(state) if r.request_id == request.related_to)
            source = runtime.scope_for(context, original)
            source.require_current()
            keys = set(scope.keys or ()).intersection(source.keys or ())
            suggestions = tuple(
                replace(row, item_ids=edits)
                for row in suggestions
                if row.entry_key in keys and (row.source_id, row.version) == (source.source_id, source.version)
            )
            if not suggestions:
                gaps.append("当前选区没有可采用的原检查建议，请核对选区。")
        current = _current_entries(scope, suggestions)
    except (ValueError, PermissionError, LookupError):
        gaps.append("选区已改变或无法读取，请重新核对。")
        return AgentFindings(gaps=tuple(gaps), coverage=tuple(coverage))
    execution = _execution_ids(request) - blocked_items if getattr(runtime, "edits_enabled", False) else set()
    reviewed, chosen = [], []
    selected = selected_refs(request, state)
    for candidate in suggestions:
        snapshot = current.get(candidate.entry_key)
        stale = (
            (candidate.source_id, candidate.version) != (scope.source_id, scope.version)
            or snapshot is None
            or not candidate.matches(snapshot)
        )
        eligible = not stale and bool(execution.intersection(candidate.item_ids))
        reviewed.append(replace(candidate, stale=stale, execution_eligible=eligible))
        if eligible and candidate.conflict:
            chosen.extend(ref for ref in candidate.refs if ref in selected)
    return AgentFindings(
        tuple(reviewed),
        tuple(gaps),
        tuple(coverage),
        any(s.execution_eligible for s in reviewed),
        tuple(chosen),
        tuple(sorted(blocked_items)),
    )


def read_agent_findings(service, context, request_id) -> AgentFindings:
    """Read-only worker query. Actual commits remain in read_request_review."""
    with service.serialized(context):
        state = service.state(context)
        return _review(service, context, _request(service, context, state, request_id), state)


def pending_choices(service, context, request):
    """Defer only automatic edits that need a user decision. Never persist this scheduling projection."""
    from .scheduler import ready_item_ids

    ready = _execution_ids(request).intersection(ready_item_ids(request))
    if not ready or not (
        request.agent_edit_sources
        or any(
            d.delegation
            and d.delegation.result_ref
            and d.execution.request_revision == request.revision
            and ready.intersection(d.execution.item_ids)
            for d in request.dispatches
        )
    ):
        return request
    review = read_agent_findings(service, context, request.request_id)
    conflicts = [row for row in review.suggestions if row.execution_eligible and row.conflict]
    decided = {row.baseline for row in conflicts if any(ref in review.selected_refs for ref in row.refs)}
    deferred = {item for row in conflicts if row.baseline not in decided for item in row.item_ids if item in ready}
    if not deferred:
        return request
    return replace(
        request,
        items=tuple(
            replace(item, waiting_reasons=("agent_choice",)) if item.item_id in deferred else item
            for item in request.items
        ),
    )


def _resolve(request, review, refs, item_ids=None, *, choosing=False):
    if not isinstance(refs, (tuple, list)) or not refs or not all(_valid_ref(ref) for ref in refs):
        raise RequestError("REQUEST_PROTOCOL_INVALID", "请提供有效的调查建议引用")
    if not review.executable:
        raise RequestError("REQUEST_STATE_CHANGED", "当前请求没有可应用的调查建议")
    execution = _execution_ids(request).difference(review.blocked_items)
    if item_ids is not None:
        if (
            not isinstance(item_ids, (list, tuple, set, frozenset))
            or not item_ids
            or not all(isinstance(item, str) for item in item_ids)
            or not execution.issuperset(item_ids)
        ):
            raise RequestError("REQUEST_SCOPE_MISMATCH", "目标必须是当前可执行的修改事项")
        execution = set(item_ids)
    owners = {d.run_id: d.execution.item_ids for d in request.dispatches if d.delegation}
    if item_id := bound_edit_item(request):
        owners.update((run, (item_id,)) for run, _ in request.agent_edit_sources)
    chosen = {}
    for ref in refs:
        row = next((s for s in review.suggestions if ref in s.refs), None)
        if row is None or not row.execution_eligible or row.stale:
            raise RequestError("REQUEST_STATE_CHANGED", "建议已过期、缺少依据或未授权")
        key = (row.source_id, row.entry_key)
        if key in chosen and chosen[key] != row:
            raise RequestError("REQUEST_PROTOCOL_INVALID", "同一词条只能选择一项建议")
        if not choosing:
            _require_selected(row, review.selected_refs)
        chosen[key] = row
    for row in chosen.values():
        if not any(r in refs and execution.intersection(owners[r["run_id"]]) for r in row.refs):
            raise RequestError("REQUEST_SCOPE_MISMATCH", "建议凭据不属于目标修改事项")
    return tuple(chosen.values())


def resolve_suggestions(service, context, request_id, finding_refs, *, item_ids=None) -> tuple[Suggestion, ...]:
    """Reauthorize the exact current choices before preparing or executing confirmed edits."""
    with service.serialized(context):
        state = service.state(context)
        request = _request(service, context, state, request_id)
        return _resolve(request, _review(service, context, request, state), finding_refs, item_ids)


def choose_suggestion(service, context, request_id, refs) -> AgentFindings:
    """Record a user's conflict resolution. This grants no approval or execution lease."""

    def save(state):
        request = _request(service, context, state, request_id)
        review = _review(service, context, request, state)
        chosen = _resolve(request, review, refs, choosing=True)
        if len(chosen) != 1 or not chosen[0].conflict:
            raise RequestError("REQUEST_PROTOCOL_INVALID", "请选择同一调查冲突中的一个候选")
        selection = chosen[0]
        retained = [
            r
            for row in review.suggestions
            if row.baseline != selection.baseline
            for r in row.refs
            if r in review.selected_refs
        ]
        state.setdefault("agent_choices", {})[request_id] = {
            "revision": request.revision,
            "refs": [*retained, *selection.refs],
        }

    with service.serialized(context):
        service.transact(context, save)
        review = read_agent_findings(service, context, request_id)
    service.notify(context.session_id)
    return review
