from dataclasses import replace

import pytest

from tests.application.terminology_sync.test_backup_executor import _inputs, _State
from transbridge.application.ports.paratranz import ExternalServiceCategory, ExternalServiceError
from transbridge.application.ports.paratranz_terms import (
    ParaTranzTerm,
    ParaTranzTermWriteResult,
    TermWriteOperation,
    TermWriteStatus,
)
from transbridge.application.terminology_sync.execution_models import TerminologySyncItemStatus
from transbridge.application.terminology_sync.executor import ExecuteTerminologyBackupRequest, TerminologyBackupExecutor
from transbridge.application.terminology_sync.models import TerminologySyncRunOutcome
from transbridge.application.terminology_sync.planner import TerminologySyncPlanner
from transbridge.application.terminology_sync.use_case import (
    AuthorizedTerminologySyncPlan,
    TerminologySyncPlanStaleError,
)


class MixedBackup:
    """One confirmed write, one timeout after commit and one explicit rejection."""

    def __init__(self) -> None:
        inputs = _inputs()
        local = inputs.local_snapshot
        decisions = tuple(
            replace(local.decisions[0], term_id=name, original=name, normalized_original=name.lower())
            for name in ("North", "South", "West")
        )
        self.inputs = replace(inputs, local_snapshot=replace(local, decisions=decisions))
        self.plan = TerminologySyncPlanner().plan(self.inputs)
        self.state = _State()
        self.executor = TerminologyBackupExecutor(self, self.state, self)
        self.calls = []
        self.terms = []

    def load_for_plan(self, plan_hash):
        assert plan_hash == self.plan.plan_hash
        if not self.state.commits:
            return self.inputs
        links = {update.link.item_id: update.link for commit in self.state.commits for update in commit.item_links}
        return replace(
            self.inputs,
            baseline=self.state.commits[-1].baseline,
            item_links=tuple(links.values()),
            remote_snapshot=replace(self.inputs.remote_snapshot, items=tuple(self.terms), observed_digest="c" * 64),
        )

    def create_term(self, project_id, write, *, cancellation=None):
        self.calls.append(write.entry.term)
        index = len(self.calls)
        if index == 3:
            raise ExternalServiceError(ExternalServiceCategory.CONFLICT, "write rejected", request_id="rejected-3")
        self.terms.append(ParaTranzTerm(index, write.entry, None, "b" * 64))
        if index == 2:
            raise ExternalServiceError(ExternalServiceCategory.TIMEOUT, "timed out")
        return ParaTranzTermWriteResult(
            TermWriteOperation.CREATE, index, None, "b" * 64, None, TermWriteStatus.CONFIRMED
        )


def test_repeated_reconciliation_preserves_rejection_and_only_retries_that_write() -> None:
    backup = MixedBackup()
    executor = backup.executor
    authorized = AuthorizedTerminologySyncPlan(backup.plan, "owner-1", "NOT_REQUIRED")
    first = executor.execute(ExecuteTerminologyBackupRequest(authorized, "first"))
    confirmed, unknown, failed = first.outcomes
    assert confirmed.status is TerminologySyncItemStatus.SUCCEEDED
    assert unknown.code == "REMOTE_TIMEOUT"
    assert failed.code == "REMOTE_CONFLICT" and failed.request_id == "rejected-3"
    assert first.reconcile_required and first.retry_token is not None
    original_calls = backup.calls.copy()

    delayed = backup.terms.pop()
    check = ExecuteTerminologyBackupRequest(authorized, "check", retry_token=first.retry_token)
    unresolved = executor.reconcile(check)
    assert unresolved.reconcile_required and failed in unresolved.outcomes
    assert backup.state.commits[-1].run.outcome is TerminologySyncRunOutcome.UNKNOWN
    blocked = executor.execute(
        ExecuteTerminologyBackupRequest(authorized, "blocked", retry_token=unresolved.retry_token)
    )
    assert blocked.reconcile_required and failed in blocked.outcomes
    assert len(backup.state.commits) == 2
    with pytest.raises(TerminologySyncPlanStaleError):
        executor.reconcile(check)

    backup.terms.append(delayed)
    checked = executor.reconcile(
        ExecuteTerminologyBackupRequest(authorized, "checked", retry_token=blocked.retry_token)
    )
    assert backup.calls == original_calls
    assert checked.partial and not checked.reconcile_required
    assert failed in checked.outcomes
    assert backup.state.commits[-1].run.outcome is TerminologySyncRunOutcome.PARTIAL
    assert [update.link.item_id for update in backup.state.commits[-1].item_links] == [unknown.item_id]
    token = checked.retry_token
    assert token is not None and not token.unknown_item_ids
    assert set(token.confirmed_item_ids) == {confirmed.item_id, unknown.item_id}
    assert token.baseline_revision == backup.state.commits[-1].baseline.revision
    with pytest.raises(ValueError, match="authorized"):
        executor.execute(
            ExecuteTerminologyBackupRequest(replace(authorized, owner_id="other"), "other", retry_token=token)
        )

    retried = executor.execute(ExecuteTerminologyBackupRequest(authorized, "retry", retry_token=token))
    assert not retried.partial and retried.retry_token is None
    assert backup.calls == [*original_calls, original_calls[2]]
    assert [update.link.item_id for update in backup.state.commits[-1].item_links] == [failed.item_id]
