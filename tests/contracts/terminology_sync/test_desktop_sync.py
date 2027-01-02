from dataclasses import asdict, replace
from types import SimpleNamespace

import pytest

from tests.application.terminology_sync import test_draft_import as inbound_data
from tests.application.terminology_sync.test_service import _Contexts, _plan, _Planning
from tests.application.terminology_sync.test_task_failure_feedback import runtime_service
from transbridge.application.contracts import RequestContext
from transbridge.application.tasks import JobSpec, JobState, TaskAccessError
from transbridge.application.terminology_sync.execution_models import (
    TerminologyBackupExecutionResult,
    TerminologySyncItemOutcome,
    TerminologySyncItemStatus,
    TerminologySyncRetryToken,
)
from transbridge.application.terminology_sync.inbound import InboundChangeKind, InboundReviewDecision
from transbridge.application.terminology_sync.inbound_service import DurableTerminologyInboundService
from transbridge.application.terminology_sync.models import TerminologySyncMode
from transbridge.application.terminology_sync.service import TerminologySyncApplicationService, owner_from_context
from transbridge.application.terminology_sync.use_case import (
    TerminologySyncPlanningUseCase,
    TerminologySyncPlanStaleError,
)
from transbridge.bootstrap.terminology import _ProductionInboundApplication
from transbridge.desktop_actions import term_review
from transbridge.ui.tools.terminology.inbound_review import InboundReviewEdit
from transbridge.ui.tools.terminology.sync_presenter import TerminologySyncPresenter

CONTEXT = RequestContext(owner_id="owner-1", project_id="project-1", variant_id="variant-1")
MODE = TerminologySyncMode.BACKUP


def _desktop(service, context=CONTEXT):
    return TerminologySyncPresenter(service, context, owner_from_context(context, entrypoint="gui"))


class _MappingContext(_Contexts):
    def __init__(self):
        self.replacements = []
        self.message = "Another translation is linked."

    def preflight(self, context, mode):
        result = super().preflight(context, mode)
        if not self.replacements:
            return replace(
                result, available=False, mapping_status="variant_mapping_conflict", diagnostics=(self.message,)
            )
        return result

    def activate_mapping(self, context, mode, *, replace_existing=False, expected=None):
        assert expected.target == self.target
        if not replace_existing:
            raise PermissionError("replace the existing mapping explicitly")
        self.replacements.append((context.project_id, context.variant_id))
        return self.preflight(context, mode)


def test_preflight_mapping_replacement_uses_target_identity_even_when_diagnostics_change():
    mapping = _MappingContext()
    desktop = _desktop(TerminologySyncApplicationService(contexts=mapping, planning=None, runtime=None, tasks=None))
    state = desktop.preflight(MODE)
    assert not state.preflight.available
    assert state.preflight.diagnostics == (mapping.message,)
    assert state.preflight.mapping_status == "variant_mapping_conflict"

    mapping.message = "Autre version associée."
    state = desktop.activate_mapping()
    assert state.preflight.available
    assert state.preflight.target == mapping.target
    assert mapping.replacements == [("project-1", "variant-1")]


def test_changed_target_cannot_receive_another_targets_mapping_approval():
    mapping = _MappingContext()
    desktop = _desktop(TerminologySyncApplicationService(contexts=mapping, planning=None, runtime=None, tasks=None))
    original = desktop.preflight(MODE)
    mapping.target = replace(original.preflight.target, remote_project_id=456)
    refreshed = desktop.activate_mapping()
    assert not mapping.replacements
    assert refreshed.preflight.target == mapping.target
    assert refreshed.confirmation_token is None


def test_plan_and_saved_cursor_pages_use_actual_desktop_page_size():
    plan = _plan()
    items = tuple(replace(plan.items[0], item_id=f"item-{index:03d}") for index in range(104))
    planning = _Planning(replace(plan, items=items, plan_hash=""))
    service = TerminologySyncApplicationService(contexts=_Contexts(), planning=planning, tasks=None, runtime=None)
    desktop = _desktop(service)
    desktop.preflight(MODE)
    first = desktop.create_plan()
    data = term_review.plan_preview(service, first.summary)
    assert data["ref"] == asdict(first.summary.ref)
    assert data["counts"] == [list(pair) for pair in first.summary.counts]
    assert data["total"] == first.plan_total == 104
    assert [entry["item_id"] for entry in data["items"]] == [item.item_id for item in first.items]
    assert len(first.items) == 100 and data["next_cursor"] == first.next_cursor.encode()
    second = desktop.load_next_page()
    page = term_review.plan_page(service, first.summary.ref, data["next_cursor"])
    assert len(page["items"]) == len(second.items) == 4
    assert [entry["item_id"] for entry in page["items"]] == [item.item_id for item in second.items]
    assert page["plan_hash"] == first.summary.ref.plan_hash
    assert page["next_cursor"] is second.next_cursor is None
    assert desktop.load_previous_page().items == first.items
    with pytest.raises(ValueError, match="invalid cursor"):
        term_review.plan_page(service, first.summary.ref, "invalid")


class _FixedPlan(TerminologySyncPlanningUseCase):
    """Keep all authorization and freshness checks, replace remote plan inputs."""

    def __init__(self, plan):
        super().__init__(inputs=None)
        self.plan = plan

    def create_plan(self, request):
        return self.plan


def test_plan_scope_and_changed_remote_inputs_invalidate_an_authorized_execution():
    plan = _plan()
    planning = _FixedPlan(replace(plan, items=(replace(plan.items[0], requires_review=True),), plan_hash=""))
    service = TerminologySyncApplicationService(contexts=_Contexts(), planning=planning, tasks=None, runtime=None)
    desktop = _desktop(service)
    desktop.preflight(MODE)
    ref = desktop.create_plan().summary.ref
    desktop.confirm()
    other = owner_from_context(replace(CONTEXT, owner_id="other"), entrypoint="gui")
    with pytest.raises(PermissionError, match="another owner scope"):
        service.issue_confirmation(ref, other)
    planning.plan = replace(planning.plan, remote_snapshot_digest="changed", plan_hash="")
    with pytest.raises(TerminologySyncPlanStaleError):
        desktop.execute()
    assert desktop.state.confirmation_token is None


@pytest.mark.parametrize("status", ["succeeded", "failed", "unknown", "exception"])
def test_confirmed_execution_status_and_recovery_use_only_owned_job_receipts(status):
    original = _plan()
    plan = replace(original, items=(replace(original.items[0], requires_review=True),), plan_hash="")
    received = []

    def run(request):
        if status == "exception":
            raise RuntimeError("远端快照已经过期")
        received.append((request.authorized_plan.confirmation_code, request.retry_token))
        if request.retry_token is not None:
            return TerminologyBackupExecutionResult(request.run_id, plan.plan_hash, ())
        item = plan.items[0]
        unknown = status == "unknown"
        token = None
        if status != "succeeded":
            token = TerminologySyncRetryToken(
                plan.line_id,
                plan.target_identity,
                plan.plan_hash,
                CONTEXT.owner_id,
                (),
                (item.item_id,) if unknown else (),
            )
        outcome = TerminologySyncItemOutcome(
            item.item_id, item.action, TerminologySyncItemStatus(status), "TEST", status
        )
        return TerminologyBackupExecutionResult(request.run_id, plan.plan_hash, (outcome,), token, unknown)

    runtime, _, _, entrypoint, _, _ = runtime_service(SimpleNamespace(execute=run, reconcile=run), plan)
    try:
        planning = _FixedPlan(plan)
        service = TerminologySyncApplicationService(
            contexts=_Contexts(), planning=planning, tasks=entrypoint, runtime=runtime
        )
        desktop = _desktop(service)
        desktop.preflight(MODE)
        desktop.create_plan()
        assert not desktop.state.can_execute
        with pytest.raises(RuntimeError, match="not executable"):
            desktop.execute()
        assert desktop.confirm().can_execute
        job = desktop.execute()
        state = desktop.complete_job(job)
        assert state.confirmation_token is None
        foreign = owner_from_context(replace(CONTEXT, session_id="other"), entrypoint="gui")
        for operation in (service.status, service.retry, service.reconcile):
            with pytest.raises(TaskAccessError):
                operation(job, foreign)
        if status == "exception":
            assert state.failure.message == "远端快照已经过期"
            assert not state.can_retry and not state.can_reconcile
            return
        assert state.result.outcomes[0].status is TerminologySyncItemStatus(status)
        rows = state.result_projection.page(0, state.result_projection.total)
        assert [row.item_id for row in rows] == [plan.items[0].item_id]
        if status == "succeeded":
            assert state.job_state is JobState.COMPLETED
            assert not state.can_retry and not state.can_reconcile
            return
        assert state.retry_token is not None
        operation, denied = ("reconcile", "retry") if status == "unknown" else ("retry", "reconcile")
        with pytest.raises(RuntimeError):
            getattr(desktop, denied)()
        next_job = getattr(desktop, operation)()
        assert received[-1] == (operation.upper(), state.retry_token)
        assert desktop.complete_job(next_job).job_state is JobState.COMPLETED
    finally:
        runtime.close()


def test_status_rejects_an_unrelated_queued_job_even_in_the_same_task_scope():
    runtime, desktop_owner, _, _, service, _ = runtime_service(None)
    try:
        desktop = _desktop(service)
        unrelated = JobSpec("operation.unrelated", "source", "input")
        desktop_job = runtime.submit(unrelated, desktop_owner).ref
        with pytest.raises(TaskAccessError, match="unknown terminology sync job"):
            desktop.complete_job(desktop_job)
    finally:
        runtime.close()


def test_inbound_listing_and_pages_match_desktop_for_default_last_and_out_of_range_offsets():
    changes = inbound_data._change_set(*(["add"] * 55))
    _, store, _, _ = inbound_data._service(changes)
    store.list_change_sets = lambda project, variant: (
        (changes,) if (project, variant) == (changes.project_id, changes.variant_id) else ()
    )
    inbound = DurableTerminologyInboundService(store, importer=None)
    service = TerminologySyncApplicationService(contexts=None, planning=None, tasks=None, runtime=None, inbound=inbound)
    desktop = _desktop(service)
    state = desktop.load_inbound()
    listing = [term_review.inbound_summary(item) for item in service.list_inbound(CONTEXT)]
    assert listing == [
        {"change_set_id": item.change_set_id, "created_at": item.created_at.isoformat(), "total": len(item.items)}
        for item in state.inbound_sets
    ]
    selected = service.get_inbound(CONTEXT, state.selected_inbound_id)
    for offset in (0, 50, 9999):
        state = desktop.page_inbound(offset)
        data = term_review.inbound_page(selected, offset)
        assert data["total"] == state.inbound_total == 55
        assert data["offset"] == state.inbound_offset == min(offset, 54)
        assert [item["item_id"] for item in data["items"]] == [item.item_id for item in state.inbound_items]
        assert data["next_offset"] == (50 if offset == 0 else None)
    other_desktop = _desktop(service, replace(CONTEXT, project_id="other"))
    assert other_desktop.load_inbound().inbound_sets == ()
    with pytest.raises(KeyError):
        other_desktop.select_inbound(changes.change_set_id)


def test_inbound_review_displays_the_same_conflicts_and_commits_only_an_audited_draft():
    changes = inbound_data._change_set("add", "add", "conflict")
    effective = (inbound_data._decision("Sword", "剑"),)

    importer, store, transactions, draft_state = inbound_data._service(changes, effective=effective)
    store.list_change_sets = lambda _project, _variant: (changes,)
    durable = DurableTerminologyInboundService(store, importer)
    reader = SimpleNamespace(read_line=lambda _conn, project, variant: draft_state.current_line(project, variant))
    inbound = _ProductionInboundApplication(store, transactions, reader, durable)
    service = TerminologySyncApplicationService(contexts=None, planning=None, tasks=None, runtime=None, inbound=inbound)
    desktop = _desktop(service)
    state = desktop.load_inbound()
    edits = tuple(
        InboundReviewEdit(item, InboundReviewDecision.EDIT, " 新盾 ")
        if item.remote is not None and item.remote.original == "Shield 2"
        else InboundReviewEdit.initial(item)
        for item in state.inbound_items
    )

    def preview(selected):
        desktop_result = desktop.inbound_preview_request(selected)()
        choices = [
            dict(item_id=edit.item.item_id, decision="edit", translation=edit.translation)
            if edit.decision is InboundReviewDecision.EDIT
            else dict(item_id=edit.item.item_id, decision=edit.decision.value)
            for edit in selected
        ]
        args = {"change_set_id": state.selected_inbound_id, "choices": choices}
        result = term_review.inbound_preview(service, CONTEXT, args)
        proposal = desktop_result.inbound_proposal
        projection = desktop_result.inbound_projection
        assert result["proposal_digest"] == proposal.proposal_digest
        assert result["counts"] == [list(pair) for pair in proposal.counts]
        assert result["diagnostics"] == list(proposal.diagnostics)
        assert result["changes"] == [
            {"item_id": row.item_id, "cells": list(row.cells)} for row in projection.page(0, projection.total)
        ]
        assert result["committable"] == proposal.committable
        return result

    blocked = preview(edits)
    assert not blocked["committable"]
    with pytest.raises(RuntimeError, match="阻断项"):
        desktop.commit_inbound()
    assert transactions.value is None
    edits = tuple(
        replace(edit, decision=InboundReviewDecision.REJECT)
        if edit.item.kind is InboundChangeKind.REMOTE_CONFLICT
        else edit
        for edit in edits
    )
    previewed = preview(edits)
    assert previewed["committable"]
    assert transactions.value is None
    committed = desktop.commit_inbound().inbound_commit
    assert store.review == committed.review_state
    assert {decision.translation for decision in transactions.value.decisions} == {"剑", "盾", "新盾"}
    assert draft_state.decisions == effective
