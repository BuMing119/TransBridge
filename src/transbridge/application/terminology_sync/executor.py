# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Safe, per-item executor for authorized terminology backup plans."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
from typing import Protocol

from transbridge.ai_translator.term_formats import TermEntry
from transbridge.application.ports.paratranz import (
    CancellationPort,
    ExternalServiceCategory,
    ExternalServiceError,
)
from transbridge.application.ports.paratranz_terms import (
    ParaTranzTerminologyPort,
    ParaTranzTermWrite,
    ParaTranzTermWriteResult,
    TermWriteOperation,
    TermWriteStatus,
)
from transbridge.application.tasks import TaskCancelled

from .execution_models import (
    TerminologyBackupExecutionResult,
    TerminologySyncItemOutcome,
    TerminologySyncItemStatus,
    TerminologySyncRetryToken,
)
from .execution_retry import build_retry_token, recovery_snapshot_matches, validate_retry_inputs, validate_retry_token
from .inbound import InboundChangeSetStorePort, InboundTerminologyChangeSet, build_inbound_change_set
from .inbound_actions import inbound_effect
from .link_updates import confirmed_link_update, unknown_link_update
from .models import (
    TerminologySyncBaseline,
    TerminologySyncCommit,
    TerminologySyncItemLink,
    TerminologySyncItemLinkUpdate,
    TerminologySyncItemOutcomeRecord,
    TerminologySyncOutcome,
    TerminologySyncRunOutcome,
    TerminologySyncRunRecord,
)
from .plan_models import TerminologySyncAction, TerminologySyncMode, TerminologySyncPlan, TerminologySyncPlanItem
from .planner import TerminologySyncPlanner, TerminologySyncPlannerInput
from .ports import TerminologySyncStatePort, TerminologySyncTargetBindingPort
from .reconciliation import reconcile_remote_writes
from .use_case import AuthorizedTerminologySyncPlan, TerminologySyncPlanStaleError


class TerminologySyncFreshInputPort(Protocol):
    def load_for_plan(self, plan_hash: str) -> TerminologySyncPlannerInput: ...


@dataclass(frozen=True, slots=True)
class ExecuteTerminologyBackupRequest:
    authorized_plan: AuthorizedTerminologySyncPlan
    run_id: str
    cancellation: CancellationPort | None = None
    retry_token: TerminologySyncRetryToken | None = None
    progress: Callable[[int, int], None] | None = None

    def __post_init__(self) -> None:
        if not self.run_id.strip():
            raise ValueError("terminology sync run ID must not be empty")


class TerminologyBackupExecutor:
    def __init__(
        self,
        remote: ParaTranzTerminologyPort,
        state: TerminologySyncStatePort,
        fresh_inputs: TerminologySyncFreshInputPort,
        *,
        planner: TerminologySyncPlanner | None = None,
        bindings: TerminologySyncTargetBindingPort | None = None,
        clock: Callable[[], datetime] | None = None,
        inbound_store: InboundChangeSetStorePort | None = None,
    ) -> None:
        self._remote = remote
        self._state = state
        self._fresh_inputs = fresh_inputs
        self._planner = planner or TerminologySyncPlanner()
        self._bindings = bindings
        self._clock = clock or (lambda: datetime.now(UTC))
        self._inbound_store = inbound_store

    def execute(self, request: ExecuteTerminologyBackupRequest) -> TerminologyBackupExecutionResult:
        plan = request.authorized_plan.plan
        if plan.mode not in {TerminologySyncMode.BACKUP, TerminologySyncMode.BIDIRECTIONAL}:
            raise ValueError("unsupported terminology sync mode")
        if plan.mode is TerminologySyncMode.BIDIRECTIONAL and self._inbound_store is None:
            raise RuntimeError("bidirectional terminology sync requires durable inbound storage")
        if request.authorized_plan.owner_id.strip() == "":
            raise ValueError("authorized backup plan requires an owner")
        retry = request.retry_token
        if retry is not None:
            validate_retry_token(retry, request.authorized_plan)
            if retry.unknown_item_ids:
                return self._reconcile_required_result(request, retry)
        total = len(plan.items)
        if request.progress:
            request.progress(0, total)
        self._require_current_binding(plan)
        current_inputs = self._fresh_inputs.load_for_plan(plan.plan_hash)
        if _cancelled(request.cancellation):
            raise TaskCancelled("terminology sync cancelled during snapshot load")
        if retry is not None:
            validate_retry_inputs(plan, current_inputs, retry, self._planner)
        else:
            current_plan = self._planner.plan(current_inputs)
            if current_plan.plan_hash != plan.plan_hash:
                raise TerminologySyncPlanStaleError("terminology sync plan changed before execution")

        started_at = self._clock()
        links = {item.item_id: item for item in current_inputs.item_links}
        outcomes: list[TerminologySyncItemOutcome] = []
        updates: list[TerminologySyncItemLinkUpdate] = []
        confirmed_ids = set(() if retry is None else retry.confirmed_item_ids)
        stop_scheduling = False
        for index, item in enumerate(plan.items):
            if request.progress and index and index % max(1, total // 100) == 0:
                request.progress(index, total)
            if item.item_id in confirmed_ids:
                outcomes.append(self._skipped(item, "ALREADY_CONFIRMED", "item was confirmed by an earlier attempt"))
                continue
            if _cancelled(request.cancellation):
                outcomes.append(self._cancelled(item))
                continue
            if stop_scheduling:
                outcomes.append(
                    self._skipped(
                        item,
                        "ABORTED_AFTER_FATAL_REMOTE_ERROR",
                        "a fatal remote error stopped further terminology requests",
                    )
                )
                continue
            if not item.action.executable_remote and item.action is not TerminologySyncAction.ADOPT_LINK:
                outcomes.append(self._skipped(item, "NO_REMOTE_WRITE", "plan item has no remote side effect"))
                continue
            outcome = self._execute_item(current_inputs, item, request.cancellation)
            outcomes.append(outcome)
            if outcome.status is TerminologySyncItemStatus.SUCCEEDED:
                updates.append(confirmed_link_update(plan, item, outcome, links.get(item.item_id)))
            elif outcome.status is TerminologySyncItemStatus.UNKNOWN:
                updates.append(unknown_link_update(plan, item, outcome, links.get(item.item_id)))
            elif outcome.code in {
                "REMOTE_AUTHENTICATION",
                "REMOTE_AUTHORIZATION",
                "REMOTE_NOT_FOUND",
                "REMOTE_RATE_LIMITED",
                "REMOTE_UNAVAILABLE",
            }:
                stop_scheduling = True

        completed_at = self._clock()
        run_outcome = _run_outcome(outcomes)
        retry_token = build_retry_token(
            request.authorized_plan,
            outcomes,
            previous=retry,
            baseline_revision=0 if current_inputs.baseline is None else current_inputs.baseline.revision + 1,
            remote_snapshot=current_inputs.remote_snapshot,
        )
        self._commit(
            request,
            current_inputs,
            outcomes,
            updates,
            run_outcome,
            started_at,
            completed_at,
            inbound_change_set=self._build_inbound_change_set(request, current_inputs, run_outcome, completed_at),
        )
        if request.progress:
            request.progress(total, total)
        return TerminologyBackupExecutionResult(
            request.run_id,
            plan.plan_hash,
            tuple(outcomes),
            retry_token=retry_token,
            reconcile_required=run_outcome is TerminologySyncRunOutcome.UNKNOWN,
        )

    def reconcile(self, request: ExecuteTerminologyBackupRequest) -> TerminologyBackupExecutionResult:
        """Resolve unknown write outcomes from a fresh read without repeating a write."""

        token = request.retry_token
        if token is None or not token.unknown_item_ids:
            raise ValueError("reconcile requires a retry token with unknown items")
        plan = request.authorized_plan.plan
        validate_retry_token(token, request.authorized_plan)
        total = len(token.unknown_item_ids)
        if request.progress:
            request.progress(0, total)
        self._require_current_binding(plan)
        inputs = self._fresh_inputs.load_for_plan(plan.plan_hash)
        if _cancelled(request.cancellation):
            raise TaskCancelled("terminology reconciliation cancelled during snapshot load")
        current_baseline_revision = None if inputs.baseline is None else inputs.baseline.revision
        if not recovery_snapshot_matches(plan, inputs, token):
            raise TerminologySyncPlanStaleError("terminology sync scope changed before reconcile")
        started_at = self._clock()
        links = {item.item_id: item for item in inputs.item_links}
        plan_items = {item.item_id: item for item in plan.items}
        unknown_items = tuple(plan_items[item_id] for item_id in token.unknown_item_ids)
        checked = reconcile_remote_writes(unknown_items, inputs.remote_snapshot)
        updates = [
            confirmed_link_update(plan, item, outcome, links.get(item.item_id))
            for item, outcome in zip(unknown_items, checked, strict=True)
            if outcome.status is TerminologySyncItemStatus.RECONCILED
        ]
        completed_at = self._clock()
        # A fresh read can only resolve unknown writes. Earlier failures still need an explicit retry.
        outcomes = checked + token.pending_outcomes
        run_outcome = _run_outcome(outcomes)
        next_token = build_retry_token(
            request.authorized_plan,
            outcomes,
            previous=token,
            baseline_revision=0 if current_baseline_revision is None else current_baseline_revision + 1,
            remote_snapshot=inputs.remote_snapshot,
        )
        self._commit(
            request,
            inputs,
            outcomes,
            updates,
            run_outcome,
            started_at,
            completed_at,
        )
        if request.progress:
            request.progress(total, total)
        return TerminologyBackupExecutionResult(
            request.run_id,
            plan.plan_hash,
            outcomes,
            retry_token=next_token,
            reconcile_required=run_outcome is TerminologySyncRunOutcome.UNKNOWN,
        )

    def _execute_item(
        self,
        inputs: TerminologySyncPlannerInput,
        item: TerminologySyncPlanItem,
        cancellation: CancellationPort | None,
    ) -> TerminologySyncItemOutcome:
        try:
            remote_term = next(
                (term for term in inputs.remote_snapshot.items if term.remote_id == item.remote_id),
                None,
            )
            if item.action is TerminologySyncAction.ADOPT_LINK:
                assert remote_term is not None
                return TerminologySyncItemOutcome(
                    item.item_id,
                    item.action,
                    TerminologySyncItemStatus.SUCCEEDED,
                    "LINK_ADOPTED",
                    "confirmed identical local and remote terminology linked without a remote write",
                    remote_id=remote_term.remote_id,
                    remote_revision=remote_term.server_revision,
                    remote_observed_digest=remote_term.observed_digest,
                )
            if item.action is TerminologySyncAction.CREATE_REMOTE:
                result = self._remote.create_term(
                    inputs.line.target.remote_project_id,
                    ParaTranzTermWrite(_entry(item), TermWriteOperation.CREATE),
                    cancellation=cancellation,
                )
            elif item.action is TerminologySyncAction.UPDATE_REMOTE:
                assert item.remote_id is not None
                result = self._remote.update_term(
                    inputs.line.target.remote_project_id,
                    ParaTranzTermWrite(
                        _entry(item),
                        TermWriteOperation.UPDATE,
                        remote_id=item.remote_id,
                        expected_revision=None if remote_term is None else remote_term.server_revision,
                        expected_digest=None if remote_term is None else remote_term.observed_digest,
                    ),
                    cancellation=cancellation,
                )
            else:
                assert item.action is TerminologySyncAction.DELETE_REMOTE
                assert item.remote_id is not None
                result = self._remote.delete_term(
                    inputs.line.target.remote_project_id,
                    item.remote_id,
                    expected_revision=None if remote_term is None else remote_term.server_revision,
                    expected_digest=None if remote_term is None else remote_term.observed_digest,
                    cancellation=cancellation,
                )
            return _remote_outcome(item, result)
        except ExternalServiceError as exc:
            unknown = exc.category in {
                ExternalServiceCategory.TIMEOUT,
                ExternalServiceCategory.TRANSPORT,
                ExternalServiceCategory.CANCELLED,
            }
            return TerminologySyncItemOutcome(
                item.item_id,
                item.action,
                TerminologySyncItemStatus.UNKNOWN if unknown else TerminologySyncItemStatus.FAILED,
                f"REMOTE_{exc.category.value.upper()}",
                str(exc),
                remote_id=item.remote_id,
                request_id=exc.request_id,
            )
        except TaskCancelled as exc:
            return TerminologySyncItemOutcome(
                item.item_id,
                item.action,
                TerminologySyncItemStatus.UNKNOWN,
                "REMOTE_CANCELLED",
                f"remote write cancellation crossed the dispatch boundary: {exc}",
                remote_id=item.remote_id,
            )

    def _require_current_binding(self, plan: TerminologySyncPlan) -> None:
        if self._bindings is None:
            return
        current = self._bindings.resolve_target_binding(plan.local_project_id)
        if (
            current is None
            or current.project_id != plan.local_project_id
            or current.target.target_id != plan.target_identity
            or current.revision != plan.binding_revision
        ):
            raise TerminologySyncPlanStaleError("terminology sync target binding changed before execution")

    def _commit(
        self,
        request: ExecuteTerminologyBackupRequest,
        inputs: TerminologySyncPlannerInput,
        outcomes: Sequence[TerminologySyncItemOutcome],
        updates: list[TerminologySyncItemLinkUpdate],
        run_outcome: TerminologySyncRunOutcome,
        started_at: datetime,
        completed_at: datetime,
        inbound_change_set: InboundTerminologyChangeSet | None = None,
    ) -> None:
        plan = request.authorized_plan.plan
        current_revision = None if inputs.baseline is None else inputs.baseline.revision
        baseline = TerminologySyncBaseline(
            plan.line_id,
            0 if current_revision is None else current_revision + 1,
            plan.local_version_id,
            plan.local_content_digest,
            inputs.remote_snapshot.observed_digest,
            _common_snapshot_digest(updates, inputs.item_links),
            request.run_id,
        )
        run = TerminologySyncRunRecord(
            request.run_id,
            plan.line_id,
            plan.plan_id,
            request.authorized_plan.owner_id,
            plan.target_identity,
            current_revision,
            run_outcome,
            started_at.isoformat(),
            completed_at.isoformat(),
        )
        records = tuple(
            TerminologySyncItemOutcomeRecord(
                outcome_id=_outcome_id(request.run_id, item.item_id, item.attempt),
                run_id=request.run_id,
                line_id=plan.line_id,
                item_id=item.item_id,
                status=_stored_status(item.status),
                code=item.code,
                message=item.message,
                recorded_at=completed_at.isoformat(),
            )
            for item in outcomes
        )
        commit = TerminologySyncCommit(run, records, baseline, tuple(updates))
        atomic_commit = getattr(self._state, "commit_run_with_inbound", None)
        if inbound_change_set is not None and callable(atomic_commit):
            atomic_commit(
                commit,
                inbound_change_set,
                expected_baseline_revision=current_revision,
            )
            return
        self._state.commit_run(commit, expected_baseline_revision=current_revision)
        if inbound_change_set is not None:
            # Non-SQLite test adapters may not expose the composite unit of
            # work; production state always takes the atomic branch above.
            self._inbound_store.save_change_set(inbound_change_set)

    @staticmethod
    def _build_inbound_change_set(
        request: ExecuteTerminologyBackupRequest,
        inputs: TerminologySyncPlannerInput,
        run_outcome: TerminologySyncRunOutcome,
        completed_at: datetime,
    ) -> InboundTerminologyChangeSet | None:
        plan = request.authorized_plan.plan
        # Retries resume outbound work. The initial commit owns the immutable inbound facts.
        if request.retry_token is not None or plan.mode is not TerminologySyncMode.BIDIRECTIONAL:
            return None
        if not any(item.remote_id is not None and inbound_effect(item.action) is not None for item in plan.items):
            return None
        return build_inbound_change_set(
            plan,
            inputs.remote_snapshot,
            source_run_id=request.run_id,
            source_run_outcome=run_outcome,
            created_at=completed_at,
        )

    @staticmethod
    def _reconcile_required_result(
        request: ExecuteTerminologyBackupRequest,
        token: TerminologySyncRetryToken,
    ) -> TerminologyBackupExecutionResult:
        plan = request.authorized_plan.plan
        outcomes = tuple(
            TerminologySyncItemOutcome(
                item_id,
                next(item.action for item in plan.items if item.item_id == item_id),
                TerminologySyncItemStatus.UNKNOWN,
                "RECONCILE_REQUIRED",
                "unknown remote outcome must be reconciled before retry",
            )
            for item_id in token.unknown_item_ids
        )
        return TerminologyBackupExecutionResult(
            request.run_id,
            plan.plan_hash,
            outcomes + token.pending_outcomes,
            retry_token=token,
            reconcile_required=True,
        )

    @staticmethod
    def _skipped(item: TerminologySyncPlanItem, code: str, message: str) -> TerminologySyncItemOutcome:
        return TerminologySyncItemOutcome(
            item.item_id,
            item.action,
            TerminologySyncItemStatus.SKIPPED,
            code,
            message,
            remote_id=item.remote_id,
        )

    @staticmethod
    def _cancelled(item: TerminologySyncPlanItem) -> TerminologySyncItemOutcome:
        return TerminologySyncItemOutcome(
            item.item_id,
            item.action,
            TerminologySyncItemStatus.CANCELLED,
            "CANCELLED",
            "terminology sync was cancelled before this item started",
            remote_id=item.remote_id,
        )


def _entry(item: TerminologySyncPlanItem) -> TermEntry:
    if item.local is None:
        raise ValueError("remote create/update requires local terminology content")
    return TermEntry(
        term=item.local.original,
        translation=item.local.translation,
        source="transbridge_project",
        case_sensitive=item.local.case_sensitive,
        variants=list(item.local.variants),
        pos=item.local.part_of_speech,
        note=item.local.note,
    )


def _remote_outcome(item: TerminologySyncPlanItem, result: ParaTranzTermWriteResult) -> TerminologySyncItemOutcome:
    status = (
        TerminologySyncItemStatus.SUCCEEDED
        if result.status is TermWriteStatus.CONFIRMED
        else TerminologySyncItemStatus.UNKNOWN
    )
    return TerminologySyncItemOutcome(
        item.item_id,
        item.action,
        status,
        "REMOTE_CONFIRMED" if status is TerminologySyncItemStatus.SUCCEEDED else "REMOTE_OUTCOME_UNKNOWN",
        "remote terminology operation confirmed"
        if status is TerminologySyncItemStatus.SUCCEEDED
        else "remote outcome unknown",
        remote_id=result.remote_id or item.remote_id,
        remote_revision=result.server_revision,
        remote_observed_digest=result.observed_digest,
        request_id=result.request_id,
    )


def _run_outcome(outcomes: Sequence[TerminologySyncItemOutcome]) -> TerminologySyncRunOutcome:
    statuses = {item.status for item in outcomes}
    if TerminologySyncItemStatus.UNKNOWN in statuses:
        return TerminologySyncRunOutcome.UNKNOWN
    if TerminologySyncItemStatus.CANCELLED in statuses:
        return TerminologySyncRunOutcome.CANCELLED
    if TerminologySyncItemStatus.FAILED in statuses:
        succeeded = any(status.confirmed for status in statuses)
        return TerminologySyncRunOutcome.PARTIAL if succeeded else TerminologySyncRunOutcome.FAILED
    return TerminologySyncRunOutcome.SUCCEEDED


def _stored_status(status: TerminologySyncItemStatus) -> TerminologySyncOutcome:
    return {
        TerminologySyncItemStatus.SUCCEEDED: TerminologySyncOutcome.CONFIRMED,
        TerminologySyncItemStatus.RECONCILED: TerminologySyncOutcome.RECONCILED,
        TerminologySyncItemStatus.UNKNOWN: TerminologySyncOutcome.UNKNOWN,
        TerminologySyncItemStatus.FAILED: TerminologySyncOutcome.FAILED,
        TerminologySyncItemStatus.SKIPPED: TerminologySyncOutcome.CONFIRMED,
        TerminologySyncItemStatus.CANCELLED: TerminologySyncOutcome.FAILED,
    }[status]


def _cancelled(cancellation: CancellationPort | None) -> bool:
    return cancellation is not None and cancellation.is_cancelled


def _outcome_id(run_id: str, item_id: str, attempt: int) -> str:
    return hashlib.sha256(f"{run_id}\0{item_id}\0{attempt}".encode()).hexdigest()


def _common_snapshot_digest(
    updates: list[TerminologySyncItemLinkUpdate],
    existing: tuple[TerminologySyncItemLink, ...],
) -> str:
    by_id = {item.item_id: item for item in existing}
    by_id.update((item.link.item_id, item.link) for item in updates)
    payload = "\n".join(
        f"{item_id}:{item.common_content_digest or '-'}:{item.tombstone.value}"
        for item_id, item in sorted(by_id.items())
        if item.common_content_digest is not None
        and item.last_outcome in {TerminologySyncOutcome.CONFIRMED, TerminologySyncOutcome.RECONCILED}
    )
    return hashlib.sha256(payload.encode()).hexdigest()


__all__ = [
    "ExecuteTerminologyBackupRequest",
    "TerminologyBackupExecutor",
    "TerminologySyncFreshInputPort",
]
