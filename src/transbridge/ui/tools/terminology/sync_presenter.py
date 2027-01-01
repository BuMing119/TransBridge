# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Qt-free presentation state for terminology synchronization."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import logging
from threading import RLock

from transbridge.application.contracts import JobRef, RequestContext
from transbridge.application.security.hitl import ConfirmationToken
from transbridge.application.tasks import JobSnapshot, JobState, OwnerRef
from transbridge.application.terminology.ports import PageRequest, SnapshotCursor
from transbridge.application.terminology_sync.draft_import_models import (
    DraftImportChoice,
    DraftImportCommitResult,
    DraftImportProposal,
)
from transbridge.application.terminology_sync.execution_models import (
    TerminologyBackupExecutionResult,
    TerminologySyncRetryToken,
)
from transbridge.application.terminology_sync.inbound import (
    INBOUND_PAGE_SIZE,
    InboundReviewPage,
    InboundTerminologyChange,
    InboundTerminologyChangeSet,
)
from transbridge.application.terminology_sync.models import TerminologySyncMode
from transbridge.application.terminology_sync.plan_models import TerminologySyncPlanItem
from transbridge.application.terminology_sync.service import (
    TerminologySyncApplicationService,
    TerminologySyncPlanSummary,
    TerminologySyncPreflight,
)
from transbridge.application.terminology_sync.task_adapter import TerminologySyncTaskFailure
from transbridge.application.terminology_sync.use_case import TerminologySyncPlanStaleError

from .inbound_review import choices_from_edits
from .sync_copy import confirmation_copy, error_text
from .sync_projection import OutcomeProjection, ProposalProjection

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TerminologySyncViewState:
    mode: TerminologySyncMode | None = None
    busy: bool = False
    preflight: TerminologySyncPreflight | None = None
    summary: TerminologySyncPlanSummary | None = None
    items: tuple[TerminologySyncPlanItem, ...] = ()
    next_cursor: SnapshotCursor | None = None
    plan_offset: int = 0
    plan_total: int = 0
    confirmation_copy: str | None = None
    confirmation_token: ConfirmationToken | None = None
    review_changed: bool = False
    job: JobSnapshot | None = None
    job_ref: JobRef | None = None
    job_state: JobState | None = None
    failure: TerminologySyncTaskFailure | None = None
    result: TerminologyBackupExecutionResult | None = None
    result_items: tuple[TerminologySyncPlanItem, ...] = ()
    inbound_sets: tuple[InboundTerminologyChangeSet, ...] = ()
    selected_inbound_id: str | None = None
    inbound_items: tuple[InboundTerminologyChange, ...] = ()
    inbound_offset: int = 0
    inbound_total: int = 0
    inbound_proposal: DraftImportProposal | None = None
    inbound_commit: DraftImportCommitResult | None = None
    error: str | None = None
    inbound_notice: str = "远端变化导入草稿后仍待复核与发布，不会影响当前翻译术语版本。"
    result_projection: OutcomeProjection | None = field(default=None, compare=False, repr=False)
    inbound_projection: ProposalProjection | None = field(default=None, compare=False, repr=False)

    def __post_init__(self):
        # Result/proposal replacement happens inside the existing sync worker.
        # Page/busy updates reuse these exact indexes without deep comparisons.
        projected = self.result_projection
        if self.result is None:
            object.__setattr__(self, "result_projection", None)
        elif projected is None or projected.source is not self.result or projected.items is not self.result_items:
            object.__setattr__(self, "result_projection", OutcomeProjection(self.result, self.result_items))
        projected = self.inbound_projection
        if self.inbound_proposal is None:
            object.__setattr__(self, "inbound_projection", None)
        elif projected is None or projected.source is not self.inbound_proposal:
            object.__setattr__(self, "inbound_projection", ProposalProjection(self.inbound_proposal))

    @property
    def can_review(self) -> bool:
        summary = self.summary
        return (
            summary is not None
            and not summary.blocked
            and not summary.has_conflicts
            and not self.busy
            and summary.execution_available
            and self.job_ref is None
            and self.error is None
        )

    @property
    def can_execute(self) -> bool:
        return self.can_review and (not self.summary.requires_confirmation or self.confirmation_token is not None)

    @property
    def retry_token(self) -> TerminologySyncRetryToken | None:
        return None if self.result is None else self.result.retry_token

    @property
    def can_retry(self) -> bool:
        token = self.retry_token
        return token is not None and not token.unknown_item_ids and not self.busy

    @property
    def can_reconcile(self) -> bool:
        token = self.retry_token
        return token is not None and bool(token.unknown_item_ids) and not self.busy


class TerminologySyncPresenter:
    BACKUP_ACTION = "备份已发布版本"
    BIDIRECTIONAL_ACTION = "双向同步"

    def __init__(
        self,
        service: TerminologySyncApplicationService,
        context: RequestContext,
        owner: OwnerRef,
    ) -> None:
        self._service = service
        self._context = context
        self._owner = owner
        self._state = TerminologySyncViewState()
        self._operation_lock = RLock()
        self._operation_generation = 0
        self._inbound_generation = 0
        self._plan_pages: list[tuple[SnapshotCursor | None, int, int]] = [(None, 0, 100)]
        self._plan_page = 0

    @property
    def state(self) -> TerminologySyncViewState:
        return self._state

    def preflight(self, mode: TerminologySyncMode) -> TerminologySyncViewState:
        mode = TerminologySyncMode(mode)
        self._begin_operation()
        self._state = TerminologySyncViewState(mode=mode)
        result = self._service.preflight(self._context, mode)
        self._state = TerminologySyncViewState(mode=mode, preflight=result)
        return self._state

    def create_plan(self) -> TerminologySyncViewState:
        if self._state.mode is None:
            raise RuntimeError("select backup or bidirectional mode before planning")
        self._begin_operation()
        try:
            summary = self._service.create_plan(self._context, self._state.mode)
            page = self._service.page_plan(summary.ref, PageRequest())
        except Exception as exc:
            logger.exception("Could not prepare terminology synchronization")
            return self.invalidate_plan(error_text(exc))
        self._plan_pages = [(None, 0, 100)]
        self._plan_page = 0
        self._state = replace(
            self._state,
            summary=summary,
            items=page.items,
            next_cursor=page.next_cursor,
            plan_offset=0,
            plan_total=page.total if page.total is not None else sum(count for _name, count in summary.counts),
            confirmation_copy=confirmation_copy(summary),
            confirmation_token=None,
            error=None,
            job=None,
            job_ref=None,
            job_state=None,
            failure=None,
            result=None,
            result_items=(),
        )
        return self._state

    def activate_mapping(self) -> TerminologySyncViewState:
        reviewed = self._state.preflight
        if reviewed is None or not reviewed.can_activate or self._state.mode is not reviewed.mode:
            raise PermissionError("no actionable terminology association was reviewed")
        self._begin_operation()
        try:
            token = None
            if reviewed.requires_replacement:
                token = self._service.issue_mapping_replacement_confirmation(
                    self._context, reviewed.mode, reviewed=reviewed
                )
            result = self._service.activate_mapping(self._context, reviewed.mode, token, reviewed=reviewed)
        except TerminologySyncPlanStaleError:
            logger.info("Terminology association changed before approval", exc_info=True)
            self._state = replace(self.preflight(reviewed.mode), review_changed=True)
            return self._state
        self._state = TerminologySyncViewState(mode=reviewed.mode, preflight=result)
        return self._state

    def decline_replacement(self) -> TerminologySyncViewState:
        reviewed = self._state.preflight
        if reviewed is not None and reviewed.requires_replacement and not self._state.busy:
            self._begin_operation()
            self._state = replace(self._state, preflight=None, review_changed=False, error=None)
        return self._state

    def prepare(self, mode: TerminologySyncMode, *, activate: bool = False) -> TerminologySyncViewState:
        if activate and mode is not self._state.mode:
            raise TerminologySyncPlanStaleError("reviewed terminology mode changed")
        state = self.activate_mapping() if activate else self.preflight(mode)
        return self.create_plan() if state.preflight and state.preflight.available else state

    def submit_review(self, *, confirm: bool) -> JobRef | TerminologySyncViewState:
        if confirm:
            self.confirm()
        try:
            return self.execute()
        except TerminologySyncPlanStaleError:
            logger.info("Terminology inputs changed before execution", exc_info=True)
            self._state = replace(self.prepare(self._state.mode), review_changed=True)
            return self._state

    def load_inbound(self, *, page_size: int = INBOUND_PAGE_SIZE) -> TerminologySyncViewState:
        values = self._service.list_inbound(self._context)
        self.invalidate_inbound_preview()
        selected = self._state.selected_inbound_id
        if selected not in {item.change_set_id for item in values}:
            selected = None if not values else values[0].change_set_id
        self._state = replace(
            self._state,
            inbound_sets=values,
            selected_inbound_id=selected,
            inbound_proposal=None,
            inbound_commit=None,
            error=None,
        )
        return self.page_inbound(0, page_size=page_size)

    def select_inbound(self, change_set_id: str, *, page_size: int = INBOUND_PAGE_SIZE) -> TerminologySyncViewState:
        if change_set_id not in {item.change_set_id for item in self._state.inbound_sets}:
            raise KeyError("unknown inbound terminology change set")
        self.invalidate_inbound_preview()
        self._state = replace(
            self._state,
            selected_inbound_id=change_set_id,
            inbound_proposal=None,
            inbound_commit=None,
        )
        return self.page_inbound(0, page_size=page_size)

    def page_inbound(self, offset: int, *, page_size: int = INBOUND_PAGE_SIZE) -> TerminologySyncViewState:
        selected = next(
            (item for item in self._state.inbound_sets if item.change_set_id == self._state.selected_inbound_id),
            None,
        )
        page = InboundReviewPage.from_items(() if selected is None else selected.items, offset, page_size)
        self._state = replace(
            self._state,
            inbound_items=page.items,
            inbound_offset=page.offset,
            inbound_total=page.total,
        )
        return self._state

    def inbound_preview_request(self, edits):
        expected = self._inbound_generation, self._state.selected_inbound_id

        def preview():
            if expected != (self._inbound_generation, self._state.selected_inbound_id):
                return self._state
            return self.preview_inbound(choices_from_edits(edits), expected=expected)

        return preview

    def preview_inbound(self, choices: tuple[DraftImportChoice, ...], *, expected=None) -> TerminologySyncViewState:
        identity = self._inbound_generation, self._state.selected_inbound_id
        if expected is not None and expected != identity:
            return self._state
        if self._state.selected_inbound_id is None:
            raise RuntimeError("select an inbound terminology change set first")
        generation = self._inbound_generation
        selection = self._service.prepare_import_selection(
            self._context,
            self._state.selected_inbound_id,
            choices,
        )
        proposal = self._service.preview_import(selection)
        projection = ProposalProjection(proposal)
        if generation != self._inbound_generation:
            return self._state
        self._state = replace(
            self._state, inbound_proposal=proposal, inbound_projection=projection, inbound_commit=None, error=None
        )
        return self._state

    def invalidate_inbound_preview(self) -> TerminologySyncViewState:
        self._inbound_generation += 1
        self._state = replace(self._state, inbound_proposal=None, inbound_commit=None, error=None)
        return self._state

    def commit_inbound(self) -> TerminologySyncViewState:
        proposal = self._state.inbound_proposal
        if proposal is None:
            raise RuntimeError("preview inbound draft changes before commit")
        if not proposal.committable:
            raise RuntimeError("仍有阻断项，请编辑或拒绝这些变化后重新预览。")
        committed = self._service.commit_import(proposal, self._context)
        self._state = replace(self._state, inbound_commit=committed, error=None)
        return self._state

    def load_next_page(self, *, limit: int = 100) -> TerminologySyncViewState:
        if self._state.summary is None or self._state.next_cursor is None:
            return self._state
        cursor = self._state.next_cursor
        offset = self._state.plan_offset + len(self._state.items)
        page = self._service.page_plan(
            self._state.summary.ref,
            PageRequest(limit=limit, cursor=cursor),
        )
        self._plan_pages = self._plan_pages[: self._plan_page + 1]
        self._plan_pages.append((cursor, offset, limit))
        self._plan_page += 1
        self._state = replace(
            self._state,
            items=page.items,
            next_cursor=page.next_cursor,
            plan_offset=offset,
        )
        return self._state

    def load_previous_page(self) -> TerminologySyncViewState:
        if self._state.summary is None or self._plan_page == 0:
            return self._state
        cursor, offset, limit = self._plan_pages[self._plan_page - 1]
        page = self._service.page_plan(self._state.summary.ref, PageRequest(limit=limit, cursor=cursor))
        self._plan_page -= 1
        self._state = replace(self._state, items=page.items, next_cursor=page.next_cursor, plan_offset=offset)
        return self._state

    def confirm(self) -> TerminologySyncViewState:
        if not self._state.can_review or self._state.confirmation_token is not None:
            raise RuntimeError("create a terminology sync plan before confirmation")
        token = self._service.issue_confirmation(self._state.summary.ref, self._owner)
        self._state = replace(self._state, confirmation_token=token, error=None)
        return self._state

    def execute(self) -> JobRef:
        summary = self._state.summary
        if summary is None or not self._state.can_execute:
            raise RuntimeError("terminology sync plan is not executable")
        self._begin_operation()
        try:
            ref = self._service.execute(summary.ref, self._owner, self._state.confirmation_token)
        except Exception as exc:
            # Any freshness or authorization failure invalidates the one-use token.
            self._state = replace(self._state, confirmation_token=None, error=error_text(exc))
            raise
        self._state = replace(self._state, busy=True, confirmation_token=None, error=None)
        self._state = replace(self._state, job_ref=ref, job=None, job_state=JobState.QUEUED, failure=None, result=None)
        return ref

    def complete_job(self, ref: JobRef) -> TerminologySyncViewState:
        with self._operation_lock:
            expected_ref, generation = self._state.job_ref, self._operation_generation
            if (expected_ref is None and generation != 0) or (expected_ref is not None and expected_ref != ref):
                return self._state
        snapshot = self._service.status(ref, self._owner)
        with self._operation_lock:
            if generation != self._operation_generation or self._state.job_ref != expected_ref:
                return self._state
            if not snapshot.is_terminal:
                self._state = replace(self._state, job=snapshot, job_ref=ref, job_state=snapshot.state, busy=True)
                return self._state
        result = self._service.result(ref, self._owner)
        read_failure = getattr(self._service, "failure", None)
        failure = read_failure(ref, self._owner) if result is None and callable(read_failure) else None
        read_items = getattr(self._service, "result_items", None)
        result_items = read_items(ref, self._owner) if result is not None and callable(read_items) else ()
        projection = self._state.result_projection
        if result is None:
            projection = None
        elif projection is None or projection.source is not result or projection.items is not result_items:
            projection = OutcomeProjection(result, result_items)
        with self._operation_lock:
            if generation != self._operation_generation or self._state.job_ref != expected_ref:
                return self._state
            self._state = replace(
                self._state,
                job=snapshot,
                job_ref=ref,
                result=result,
                busy=False,
                job_state=getattr(snapshot, "state", None),
                failure=failure,
                confirmation_token=None,
                result_items=result_items,
                result_projection=projection,
            )
            return self._state

    def retry(self) -> JobRef:
        token = self._state.retry_token
        if token is None or token.unknown_item_ids:
            raise RuntimeError("unknown remote outcomes must be reconciled before retry")
        self._begin_operation()
        ref = self._service.retry(self._state.job_ref, self._owner)
        self._state = replace(
            self._state,
            job_ref=ref,
            job=None,
            job_state=JobState.QUEUED,
            result=None,
            failure=None,
            busy=True,
            error=None,
        )
        return ref

    def reconcile(self) -> JobRef:
        token = self._state.retry_token
        if token is None or not token.unknown_item_ids:
            raise RuntimeError("reconcile is available only for unknown remote outcomes")
        self._begin_operation()
        ref = self._service.reconcile(self._state.job_ref, self._owner)
        self._state = replace(
            self._state,
            job_ref=ref,
            job=None,
            job_state=JobState.QUEUED,
            result=None,
            failure=None,
            busy=True,
            error=None,
        )
        return ref

    def update_job(self, snapshot: JobSnapshot) -> TerminologySyncViewState:
        self._state = replace(
            self._state, job=snapshot, job_ref=snapshot.ref, job_state=snapshot.state, busy=not snapshot.is_terminal
        )
        return self._state

    def observe_activity(self, ref: JobRef, state: JobState, *, terminal: bool) -> bool:
        with self._operation_lock:
            current_ref = self._state.job_ref
            # Unbound history may restore a fresh window, but cannot replace a
            # user's newer operation. execute/retry bind their own returned ref.
            if (current_ref is None and self._operation_generation != 0) or (
                current_ref is not None and current_ref != ref
            ):
                return False
            self._state = replace(self._state, job_ref=ref, job_state=state, busy=not terminal)
            return True

    def invalidate_plan(self, reason: str) -> TerminologySyncViewState:
        self._begin_operation()
        self._state = replace(
            self._state,
            summary=None,
            items=(),
            next_cursor=None,
            plan_offset=0,
            plan_total=0,
            confirmation_token=None,
            confirmation_copy=None,
            error=reason,
            busy=False,
        )
        return self._state

    def report_error(self, error: object) -> TerminologySyncViewState:
        if isinstance(error, Exception):
            logger.warning("Terminology synchronization operation failed", exc_info=error)
        self._state = replace(self._state, busy=False, error=error_text(error), confirmation_token=None)
        return self._state

    def _begin_operation(self):
        with self._operation_lock:
            self._operation_generation += 1


__all__ = ["TerminologySyncPresenter", "TerminologySyncViewState"]
