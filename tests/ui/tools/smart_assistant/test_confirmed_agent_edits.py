# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Investigated edits travel through a real Session, project command and round undo."""

from dataclasses import replace
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.application.assistant_requests.test_agent_access import _commit
from tests.application.assistant_requests.test_request_repository import _proposal, composed
from tests.routing_fixtures import apply_routing_fixture
from tests.ui.fixtures.current_editing import current_project_factory
from tests.ui.tools.smart_assistant.test_confirmed_entry_edits import _gate
from transbridge.application.assistant_agents.read_evidence import ReadEvidence
from transbridge.application.assistant_requests.agent_findings import (
    choose_suggestion,
    pending_choices,
    read_agent_findings,
)
from transbridge.application.assistant_requests.agent_results import read_agent_result, verified_material
from transbridge.application.assistant_requests.models import (
    AssistantExecutionRef,
    Delegation,
    ExecutionDispatch,
    ItemKind,
    ItemStatus,
    RequestError,
    RequestStatus,
)
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.smart_assistant.agent_edit_review import ApprovedEdits
from transbridge.smart_assistant.guardrails.input_validator import InputValidationGuard
from transbridge.smart_assistant.operation_preview import bind_entry_edit_review, build_operation_previews
from transbridge.smart_assistant.request_execution import RequestExecutionGate
from transbridge.smart_assistant.request_scope import capture_agent_scope
from transbridge.smart_assistant.tool_registry import ToolRegistry
from transbridge.smart_assistant.tools import register_all
from transbridge.smart_assistant.tools.base import execute_with_guardrails
from transbridge.smart_assistant.tools.types.execution_context import ExecutionContext
from transbridge.ui.tools.smart_assistant.request_confirmation_binding import RequestConfirmationBinding

__all__ = ["composed", "current_project_factory"]

STEP = {"tool": "edit_translation", "args": {"entry_id": "target", "new_translation": "剑"}}
GROUP = {
    "tool": "edit_translation",
    "args": dict(STEP["args"], additional_edits=[{"entry_id": "second", "new_translation": "盾"}]),
}


def _context(gate, app):
    ctx = ExecutionContext(app_context=app, assistant_gate=gate, assistant_required=True, request_context=gate.context)
    ctx.selected_entries = (app.collection.get("target"), app.collection.get("second"))
    return ctx


def _material(scope, request, *, dispatch="dispatch", run="run"):
    owner = {"request_id": request.request_id, "dispatch_id": dispatch, "run_id": run, "revision": request.revision}
    ledger = ReadEvidence(scope, **owner)
    observations = ledger.entries(scope.keys, offset=0, limit=100)
    ledger.confirm_delivery("attempt", observations)
    findings = []
    for row, text in zip(observations, ("剑", "盾"), strict=True):
        ids = [row["evidence_id"]]
        findings.append({
            "reason": "调查" + text,
            "suggestion": text,
            "evidence_ids": ids,
            "evidence": ledger.evidence(ids),
        })
    return {
        "kind": "assistant_agent_result",
        "version": 1,
        **owner,
        "coverage": ledger.coverage(),
        "findings": findings,
    }


@pytest.fixture
def investigated(composed, current_project_factory):
    register_all()
    project = current_project_factory([
        TranslationEntry("target", "target", "Sword", "甲", 1, "BOOK:FULL"),
        TranslationEntry("second", "second", "Shield", "乙", 1, "BOOK:FULL"),
    ])
    app = project.context
    gate = _gate(composed, project)
    service, context = gate.service, gate.context
    request = gate.current_request()
    scope = capture_agent_scope(_context(gate, app))
    material = _material(scope, request)
    ref = service.transcript_store.write_artifact(context.session_id, json.dumps(material).encode())
    grant = Delegation("batch", 0, "fixed", "术语检查", ("read_entries",), (), ref.path)
    execution = AssistantExecutionRef(
        request.request_id, request.revision, ("edit",), "attempt", material["dispatch_id"], "turn", context.session_id
    )
    dispatch = ExecutionDispatch(material["dispatch_id"], execution, "job", "run", "completed", 4, delegation=grant)
    service.transact(
        context,
        lambda state: state.update(
            requests=[replace(request, dispatches=(dispatch,)).to_dict()],
            agent_results={"run": {"count": 2, "coverage": material["coverage"]}},
        ),
        artifact_refs=(ref,),
    )
    service.agent_runtime = SimpleNamespace(
        authorized=lambda _ctx, _r, d: d.delegation.scope_ref == "fixed",
        scope_for=lambda _ctx, _r: capture_agent_scope(_context(gate, app)),
        grants_for=lambda *_: {"read_entries"},
        edits_enabled=True,
    )
    return project, gate


def _manual_change(project, key="target"):
    app = project.context
    assert app.update_projected_entry(
        app.collection.get(key).identity,
        translation="manual",
        stage=1,
        expected_project_revision=app.project_revision,
        expected_variant_revision=app.variant_revision,
        expected_variant_ref=project.variant_ref,
    ).is_success


def _completed_checks(project, gate, *, conflict=False):
    service, context = gate.service, gate.context
    service.scheduler.release(gate.admission)
    request = gate.current_request()
    scope = capture_agent_scope(_context(gate, project.context))
    dispatch = request.dispatches[0]
    material = _material(scope, request, dispatch="other", run="tone")
    material["findings"][0]["suggestion"] = "剑刃"
    ref = service.transcript_store.write_artifact(context.session_id, json.dumps(material).encode())
    other = replace(
        dispatch,
        dispatch_id="other",
        execution=replace(dispatch.execution, dispatch_id="other"),
        run_id="tone",
        job_id="other",
        delegation=replace(dispatch.delegation, result_ref=ref.path, goal="语气检查" if not conflict else "术语核对"),
    )
    completed = replace(
        request,
        items=(replace(request.items[0], kind=ItemKind.ANSWER, status=ItemStatus.SATISFIED),),
        status=RequestStatus.COMPLETED,
        dispatches=(dispatch, other),
    )

    def save(state):
        state["requests"] = [completed.to_dict()]
        state["agent_results"]["tone"] = {"count": 2, "coverage": material["coverage"]}

    service.transact(context, save, artifact_refs=(ref,))
    return completed


def _route_edit(gate, parent, text="只改术语", *, span=None, selected=("target", "second")):
    service, context = gate.service, gate.context
    service.accept_input(context, text, selection={"selected_entry_ids": list(selected)})
    batch = service.prepare_batch(context)
    proposal = _proposal(batch)
    proposal["directives"][0].update(
        action="FOLLOW_UP",
        expected_revision=parent.revision,
        target_id=parent.request_id,
        items=[{"item_id": "follow", "kind": "execution", "description": "应用全部建议"}],
        span=span or [0, len(text)],
    )
    return apply_routing_fixture(service, context, batch.batch_id, proposal)


def _follow_up(gate, parent, text="只改术语", **options):
    service, context = gate.service, gate.context
    state = _route_edit(gate, parent, text, **options)
    previous, follow = service.requests(state)
    assert previous == parent and follow.related_to == parent.request_id
    assert follow.work_round_id != parent.work_round_id
    turn = service.scheduler.select_next_turn(
        context.session_id, "view", (follow,), allowed_tools=("edit_translation", "read_agent_result")
    )
    return RequestExecutionGate(service, context, turn.admission)


@pytest.mark.parametrize("stale", [False, True])
def test_completed_check_follow_up_owns_confirmation_commit_and_undo(investigated, stale):
    project, gate = investigated
    parent = _completed_checks(project, gate)
    service, context = gate.service, gate.context
    assert not read_agent_findings(service, context, parent.request_id).executable
    gate = _follow_up(gate, parent, "术语直接改，称呼先别动" if not stale else "只改术语")
    follow = gate.current_request()
    assert follow.agent_edit_sources == (("run", 4),)
    page = read_agent_result(service, context, follow.request_id, run_id="run", version=4, offset=0, limit=8000)
    assert json.loads(page["text"]) == [
        {"index": 0, "entry_id": "target", "new_translation": "剑"},
        {"index": 1, "entry_id": "second", "new_translation": "盾"},
    ]
    with pytest.raises(RequestError):
        verified_material(service, context, follow.request_id, "run", 4)
    with pytest.raises(RequestError):
        read_agent_result(service, context, follow.request_id, run_id="tone", version=4, offset=0, limit=8000)
    other = {"tool": "edit_translation", "args": dict(GROUP["args"], new_translation="剑刃")}
    ctx = _context(gate, project.context)
    (invalid,) = build_operation_previews([other], ctx)
    assert not invalid.edit_review
    assert "EDIT_REVIEW_STALE" not in invalid.notice and "核对" in invalid.notice
    (preview,) = build_operation_previews([GROUP], ctx)
    assert preview.edit_review, preview.notice
    approved = _confirm_group(gate)
    if stale:
        _manual_change(project, "second")
    result = _submit(project, approved, preview.edit_review, GROUP)
    assert not _submit(project, approved, preview.edit_review, GROUP).success
    (effect,) = gate.current_request().effects
    assert service.requests(service.state(context))[0] == parent
    actual = [project.context.collection.get(key).translation for key in ("target", "second")]
    if stale:
        assert not result.success and effect.status == "failed"
        assert actual == ["甲", "manual"]
        assert result.error_code == "EDIT_REVIEW_STALE"
        assert [row["status"] for row in result.failed_items] == ["skipped", "changed"]
        assert [row["reason"] for row in result.failed_items] == [
            "同批其他词条已改动，未提交。",
            "词条已改动，请重新核对。",
        ]
        return
    assert result.success and effect.status == "succeeded", result
    assert actual == ["剑", "盾"]
    service.update_request(context, follow.request_id, lambda r: replace(r, status=RequestStatus.COMPLETED))
    service.undo.undo(context, follow.work_round_id)
    restored = project.harness.service.active.variant.snapshot().entries
    assert {e.entry_key.local_key: e.translation for e in restored} == {"target": "甲", "second": "乙"}


@pytest.mark.parametrize(
    ("text", "span", "conflict"),
    [("只改术语", None, True), ("不要只改术语", [2, 6], False), ("查看术语建议", None, False), ("改标点", None, False)],
)
def test_model_cannot_assign_unspecified_rejected_or_ambiguous_checks(investigated, text, span, conflict):
    project, gate = investigated
    parent = _completed_checks(project, gate, conflict=conflict)
    state = _route_edit(gate, parent, text, span=span)
    assert gate.service.requests(state) == (parent,)
    assert state["batches"][-1]["batch"]["receipts"][0]["status"] == "clarified"


@pytest.mark.parametrize("damage", ["original", "follow", "version", "selection"])
def test_follow_up_rechecks_scope_and_permissions(investigated, damage):
    project, gate = investigated
    parent = _completed_checks(project, gate)
    gate = _follow_up(gate, parent, selected=("second",) if damage == "selection" else ("target", "second"))
    runtime = gate.service.agent_runtime
    if damage == "selection":

        def partial(context, request):
            ctx = _context(gate, project.context)
            if request != parent:
                ctx.selected_entries = ctx.selected_entries[1:]
            return capture_agent_scope(ctx)

        runtime.scope_for = partial
        page = read_agent_result(
            gate.service, gate.context, gate.admission.request_id, run_id="run", version=4, offset=0, limit=8000
        )
        assert json.loads(page["text"]) == [{"index": 1, "entry_id": "second", "new_translation": "盾"}]
        (preview,) = build_operation_previews([GROUP], _context(gate, project.context))
        assert not preview.edit_review
        return
    review = _approve(project, gate)
    if damage == "original":
        runtime.authorized = lambda *_: False
    elif damage == "follow":
        runtime.grants_for = lambda *_: set()
    else:
        gate.service.update_request(
            gate.context,
            parent.request_id,
            lambda r: replace(r, dispatches=(replace(r.dispatches[0], last_sequence=5), r.dispatches[1])),
        )
    assert not _submit(project, gate, review).success
    assert project.context.collection.get("target").translation == "甲"


def test_follow_up_choice_is_not_an_approval_and_replay_rechecks_both_permissions(investigated):
    project, gate = investigated
    gate = _follow_up(gate, _completed_checks(project, gate), "采纳全部建议")
    service, context, request = gate.service, gate.context, gate.current_request()
    report = read_agent_findings(service, context, request.request_id)
    sword = next(s for s in report.suggestions if s.suggestion == "剑")
    assert sword.conflict and pending_choices(service, context, request).items[0].waiting_reasons
    choose_suggestion(service, context, request.request_id, sword.refs)
    assert pending_choices(service, context, request) == request and not gate.current_request().effects
    assert not _submit(project, gate, None).success

    def page():
        return read_agent_result(service, context, request.request_id, run_id="run", version=4, offset=0, limit=8000)

    result = _commit(service, context, gate.admission, "read_agent_result", "page", page)
    assert "剑" in service.read_result(context, request.request_id, result["message_id"])["text"]
    review = _approve(project, gate)
    other = next(s for s in report.suggestions if s.suggestion == "剑刃")
    choose_suggestion(service, context, request.request_id, other.refs)
    assert not _submit(project, gate, review).success
    assert project.context.collection.get("target").translation == "甲"
    service.agent_runtime.grants_for = lambda *_: set()
    with pytest.raises(RequestError):
        service.read_result(context, request.request_id, result["message_id"])


def _approve(project, gate):
    (preview,) = build_operation_previews([STEP], _context(gate, project.context))
    assert preview.edit_review, preview.notice
    gate.approved_edits = ApprovedEdits.from_card("approval", [STEP])
    return preview.edit_review


def _confirm_group(gate):
    """Consume the saved card after its presentation has released the original turn."""
    controller = SimpleNamespace(
        state=SimpleNamespace(value="awaiting"),
        pending_confirmation_id="approval",
        accepts_confirmation=lambda identity: identity == "approval",
    )
    conversation = SimpleNamespace(get_transcript=list, get_loaded_tool_namespaces=lambda: ["editor"])
    facade = SimpleNamespace(_controller=controller, _conversation=conversation, add_system_message=Mock())
    binding = SimpleNamespace(
        facade=facade,
        service=gate.service,
        context=gate.context,
        admission=gate.admission,
        view_id="view",
        wake=Mock(),
        _closed=False,
        _active=True,
    )

    def release(*, interrupt=False):
        gate.service.scheduler.release(binding.admission)
        binding.admission = None

    def rebind():
        binding.gate = RequestExecutionGate(gate.service, gate.context, binding.admission)

    binding.release = release
    binding._set_gate = rebind
    approvals = RequestConfirmationBinding(binding)
    consume = approvals.validator()
    approvals.capture({"mode": "react", "steps": [GROUP]})
    assert binding.admission is None and not gate.current_request().effects
    assert consume(), facade.add_system_message.call_args
    assert not consume()
    return binding.gate


def _submit(project, gate, review, step=STEP):
    ctx = _context(gate, project.context)
    ctx.entry_edit_review = review
    return execute_with_guardrails(ToolRegistry.get(step["tool"]), step["args"], ctx, [InputValidationGuard()])


def test_manual_change_after_investigation_is_not_recaptured_as_approved(investigated):
    project, gate = investigated
    _manual_change(project)
    (preview,) = build_operation_previews([STEP], _context(gate, project.context))
    assert preview.edit_review is None and not preview.resolved
    assert project.context.collection.get("target").translation == "manual"
    assert not gate.current_request().effects


@pytest.mark.parametrize("change", ["entry", "permission", "feature", "grant", "approval"])
def test_change_after_card_blocks_commit(investigated, change, monkeypatch):
    project, gate = investigated
    runtime = gate.service.agent_runtime
    original = runtime.scope_for
    valid = True
    runtime.scope_for = lambda *args: original(*args).restricted_to(lambda: valid)
    review = _approve(project, gate)
    if change == "entry":
        _manual_change(project)
    elif change == "permission":
        gate.service.agent_runtime.authorized = lambda *_: False
    elif change == "grant":
        valid = False
        runtime.scope_for = original
    elif change == "approval":
        commit = gate.commit

        def revoke(*args, **kwargs):
            gate.approved_edits = None
            return commit(*args, **kwargs)

        monkeypatch.setattr(gate, "commit", revoke)
    else:
        gate.service.agent_runtime.edits_enabled = False
    result = _submit(project, gate, review)
    assert not result.success
    assert project.context.collection.get("target").translation == ("manual" if change == "entry" else "甲")
    assert all(effect.status == "failed" for effect in gate.current_request().effects)


def test_disabled_and_unbound_edits_stay_read_only(investigated):
    project, gate = investigated
    gate.service.agent_runtime.edits_enabled = False
    ctx = _context(gate, project.context)
    (preview,) = build_operation_previews([GROUP], ctx)
    assert not preview.edit_review and not preview.resolved
    assert not _submit(project, gate, None).success
    assert not _submit(project, gate, None, GROUP).success
    assert not ToolRegistry.get("edit_translation").execute(STEP["args"], ctx).success
    assert not gate.current_request().effects
    assert project.context.collection.get("target").translation == "甲"


def test_cannot_bypass_card_or_change_the_args(investigated):
    project, gate = investigated
    ctx = _context(gate, project.context)
    with pytest.raises(ValueError, match="确认卡"):
        bind_entry_edit_review(STEP, ctx, lambda step: None)
    (preview,) = build_operation_previews([STEP], ctx)
    assert preview.edit_review, preview.notice
    assert not _submit(project, gate, preview.edit_review).success
    gate.approved_edits = ApprovedEdits.from_card("approval", [STEP])
    for step in [
        {"tool": "edit_translation", "args": dict(STEP["args"], new_translation="刀")},
        {"tool": "edit_translation", "args": dict(STEP["args"], new_stage=3)},
        {"tool": "set_stage", "args": {"entry_ids": ["target"], "stage": 3}},
    ]:
        (invalid,) = build_operation_previews([step], ctx)
        assert not invalid.edit_review
        assert not _submit(project, gate, preview.edit_review, step).success
    assert not gate.current_request().effects
    assert project.context.collection.get("target").translation == "甲"


def test_duplicate_approval_has_one_receipt_and_one_undo(investigated):
    project, gate = investigated
    review = _approve(project, gate)
    result = _submit(project, gate, review)
    assert result.success, result
    assert project.context.collection.get("target").translation == "剑"
    assert not _submit(project, gate, review).success
    request = gate.current_request()
    (effect,) = request.effects
    assert effect.status == "succeeded" and effect.approval_id == "approval:0"
    assert json.loads(effect.receipt)["result"]["data"]["finding_refs"] == [{"run_id": "run", "version": 4, "index": 0}]
    gate.service.update_request(gate.context, request.request_id, lambda r: replace(r, status=RequestStatus.COMPLETED))
    gate.service.undo.undo(gate.context, request.work_round_id)
    restored = project.harness.service.active.variant.snapshot().entries
    assert {e.entry_key.local_key: e.translation for e in restored} == {"target": "甲", "second": "乙"}


@pytest.mark.parametrize("stale", [False, True])
def test_group_is_one_confirmed_effect_without_partial_writes(investigated, stale):
    project, gate = investigated
    ctx = _context(gate, project.context)
    assert "additional_edits" not in ToolRegistry.get("edit_translation").parameters["properties"]
    assert not InputValidationGuard().before_execute(GROUP, ctx).allowed
    (preview,) = build_operation_previews([GROUP], ctx)
    assert preview.edit_review, preview.notice
    assert [r.after for r in preview.entries] == ["剑", "盾"]
    assert all("调查" + r.after in r.detail for r in preview.entries)
    gate = _confirm_group(gate)
    if stale:
        _manual_change(project, "second")
    result = _submit(project, gate, preview.edit_review, GROUP)
    request = gate.current_request()
    (effect,) = request.effects
    entries = project.context.collection
    if stale:
        assert not result.success and effect.status == "failed"
        assert [row["entry_id"] for row in result.failed_items] == ["target", "second"]
        assert [entries.get(key).translation for key in ("target", "second")] == ["甲", "manual"]
        return
    assert result.success, result
    assert [entries.get(key).translation for key in ("target", "second")] == ["剑", "盾"]
    assert json.loads(effect.receipt)["result"]["data"]["committed"] == [
        {"entry_id": key, "finding_refs": [{"run_id": "run", "version": 4, "index": index}]}
        for index, key in enumerate(("target", "second"))
    ]
    gate.service.update_request(gate.context, request.request_id, lambda r: replace(r, status=RequestStatus.COMPLETED))
    gate.service.undo.undo(gate.context, request.work_round_id)
    restored = project.harness.service.active.variant.snapshot().entries
    assert {e.entry_key.local_key: e.translation for e in restored} == {"target": "甲", "second": "乙"}
