# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Connect verified investigation proposals to the normal editor confirmation and effect."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING

from transbridge.application.assistant_requests.admission import get_effect
from transbridge.application.assistant_requests.models import ItemKind, ItemStatus, RequestError
from transbridge.application.workbench_edits import translation_edit

from .request_scope import capture_agent_scope

if TYPE_CHECKING:
    from transbridge.application.assistant_agents.findings import Suggestion


ADDITIONAL_EDITS_SCHEMA = {
    "type": "array",
    "description": "Include the other verified suggestions here for a single atomic confirmation and edit.",
    "minItems": 1,
    "items": {
        "type": "object",
        "properties": {"entry_id": {"type": "string"}, "new_translation": {"type": "string"}},
        "required": ["entry_id", "new_translation"],
        "additionalProperties": False,
    },
}


def investigation_schema(schema: dict) -> dict:
    """Keep the editor registry, ordinary calls and MCP on their original contract."""
    scoped = deepcopy(schema)
    scoped["properties"].pop("new_stage", None)
    scoped["properties"]["additional_edits"] = deepcopy(ADDITIONAL_EDITS_SCHEMA)
    return scoped


def has_agent_review(context):
    review = getattr(context, "entry_edit_review", None)
    return isinstance(getattr(review, "agent", None), AgentEditReview)


def has_investigation(request):
    # An answer-only investigation does not authorize edits through a sibling execution item.
    return bool(request.agent_edit_sources) or any(
        d.delegation is not None and d.execution.request_revision == request.revision for d in request.dispatches
    )


def needs_edit_card(gate):
    return gate is not None and has_investigation(gate.current_request())


def _require_enabled(gate):
    runtime = getattr(gate.service, "agent_runtime", None)
    if not getattr(runtime, "edits_enabled", False):
        raise RequestError("REQUEST_PROTOCOL_INVALID", "调查建议的集中修改未开启，未提交修改。")


def _check_baseline(context, edits, proposals):
    current = capture_agent_scope(context)
    app = context.app_context
    if (
        context._target_project_revision != app.project_revision
        or context._target_variant_revision != app.variant_revision
        or len(edits) != len(proposals)
        or any(
            proposal.source_id != current.source_id
            or proposal.version != current.version
            or not proposal.matches(edit.before)
            or edit.translation != proposal.suggestion
            or edit != translation_edit(edit.before, proposal.suggestion)
            or not edit.changed
            for edit, proposal in zip(edits, proposals, strict=True)
        )
    ):
        raise RequestError("EDIT_REVIEW_STALE", "来源、版本、词条原值或建议已变化，请重新调查。")
    current.require_current()


@dataclass(frozen=True, slots=True)
class AgentEditReview:
    request_id: str
    revision: int
    lease_epoch: int
    item_id: str
    suggestions: tuple[Suggestion, ...]
    materials: tuple
    require_current: tuple[Callable[[], None], ...]

    def validate(self, gate, context, edits):
        _require_enabled(gate)
        admission = gate.admission
        state = gate.service.state(gate.context)
        request = next((r for r in gate.service.requests(state) if r.request_id == self.request_id), None)
        if request is None:
            raise RequestError("REQUEST_STATE_CHANGED", "调查请求不存在。")
        effect = get_effect(request, context.assistant_effect_id)
        if (
            admission.request_id != self.request_id
            or admission.request_revision != self.revision
            or admission.request_lease_epoch != self.lease_epoch
            or self.item_id not in admission.ready_item_ids
            or effect.execution.item_ids != (self.item_id,)
            or gate.approved_edits is None
            or gate.approved_edits.identify(context.entry_edit_review.args) != effect.approval_id
            or not any(
                item.item_id == self.item_id
                and item.kind == ItemKind.EXECUTION
                and item.status in {ItemStatus.PENDING, ItemStatus.WAITING, ItemStatus.RUNNING}
                for item in request.items
            )
        ):
            raise RequestError("EDIT_REVIEW_STALE", "调查建议与当前确认事项不一致。")
        for check in self.require_current:
            check()
        _check_baseline(context, edits, self.suggestions)
        materials = _materials(gate, request, state, self.suggestions)
        if self.materials != materials:
            raise RequestError("EDIT_REVIEW_STALE", "调查依据已变化，请重新核对。")


def _materials(gate, request, state, suggestions):
    from transbridge.application.assistant_requests.agent_access import require_agent_access
    from transbridge.application.assistant_requests.agent_edit_sources import edit_sources
    from transbridge.application.assistant_requests.agent_findings import require_choice

    for suggestion in suggestions:
        require_choice(request, state, suggestion)
    versions = {(ref["run_id"], ref["version"]) for s in suggestions for ref in s.refs}
    if request.agent_edit_sources:
        sources = edit_sources(gate.service, gate.context, request, state)
        if not versions.issubset(request.agent_edit_sources):
            raise RequestError("EDIT_REVIEW_STALE", "原检查与确认的建议不一致。")
        return sources
    for run_id, version in versions:
        dispatch = require_agent_access(gate.service, gate.context, request.request_id, run_id, state=state)
        if dispatch.last_sequence != version or not dispatch.delegation.result_ref:
            raise RequestError("EDIT_REVIEW_STALE", "调查依据已失效。")
    return tuple(d for d in request.dispatches if d.delegation and d.execution.request_revision == request.revision)


def prepare_agent_review(context, tool, args, prepared):
    """Run on the card preview worker. Determine refs from trusted results, never from tool arguments."""
    gate = getattr(context, "assistant_gate", None)
    if not needs_edit_card(gate):
        return None
    _require_enabled(gate)
    from .tools._editor_edits import translation_rows

    request = gate.current_request()
    items = tuple(
        i.item_id for i in request.items if i.kind == ItemKind.EXECUTION and i.item_id in gate.admission.ready_item_ids
    )
    if (
        len(items) != 1
        or tool != "edit_translation"
        or set(args) - {"additional_edits"} != {"entry_id", "new_translation"}
    ):
        raise RequestError("REQUEST_PROTOCOL_INVALID", "集中修改仅允许对单个执行事项采用已核验的译文建议。")
    with gate.service.serialized(gate.context):
        suggestions = _resolve(gate, request, items, prepared.edits, translation_rows(args))
        _check_baseline(context, prepared.edits, suggestions)
        try:
            state = gate.service.state(gate.context)
            owners = [request]
            if request.agent_edit_sources:
                owners.extend(r for r in gate.service.requests(state) if r.request_id == request.related_to)
            checks = tuple(gate.service.agent_runtime.scope_for(gate.context, r).require_current for r in owners)
            for check in checks:
                check()
        except (PermissionError, LookupError) as exc:
            raise RequestError("REQUEST_SCOPE_MISMATCH", "调查授权已失效，请重新核对。") from exc
        return AgentEditReview(
            request.request_id,
            request.revision,
            request.lease_epoch,
            items[0],
            suggestions,
            _materials(gate, request, state, suggestions),
            checks,
        )


def _resolve(gate, request, items, edits, rows):
    from transbridge.application.assistant_requests.agent_findings import read_agent_findings, resolve_suggestions

    report = read_agent_findings(gate.service, gate.context, request.request_id)
    available = {
        (candidate.entry_key, candidate.suggestion): candidate
        for candidate in report.suggestions
        if candidate.execution_eligible and not candidate.stale
    }
    refs = []
    for edit, row in zip(edits, rows, strict=True):
        match = available.get((edit.before.entry_key, row["new_translation"]))
        if match is None or not match.matches(edit.before):
            raise RequestError("EDIT_REVIEW_STALE", "没有与当前词条及原值一致的有效调查建议，请重新核对。")
        refs.extend(match.refs)
    return resolve_suggestions(gate.service, gate.context, request.request_id, refs, item_ids=items)


@dataclass(frozen=True, slots=True)
class ApprovedEdits:
    """Live confirmation identity shared only with the admitted execution and its plan."""

    confirmation_id: str
    entries: tuple[dict, ...]

    @classmethod
    def from_card(cls, confirmation_id, steps):
        return cls(confirmation_id, tuple(deepcopy(s["args"]) for s in steps if s.get("tool") == "edit_translation"))

    def identify(self, args):
        if not self.confirmation_id or self.entries.count(args) != 1:
            raise RequestError("CONFIRMATION_STALE", "确认卡中没有唯一匹配的译文修改。")
        return f"{self.confirmation_id}:{self.entries.index(args)}"


def edit_approval_id(request, items, tool, args, context, approvals):
    """Gate every write on a delegated execution item, even if a different tool was proposed."""
    if not has_investigation(request) or tool == "stop_task":
        return ""
    review = getattr(context, "entry_edit_review", None)
    if (
        tool != "edit_translation"
        or approvals is None
        or not has_agent_review(context)
        or review.tool != tool
        or review.args != args
        or items != (review.agent.item_id,)
    ):
        raise RequestError("CONFIRMATION_STALE", "调查结果只能经原请求确认卡提交已核验的译文。")
    identity = approvals.identify(args)
    if any(effect.approval_id == identity for effect in request.effects):
        raise RequestError("CONFIRMATION_STALE", "此项确认已使用，请核对原提交结果。")
    return identity
