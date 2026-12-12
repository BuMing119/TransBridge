from __future__ import annotations

from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tests.application.terminology_sync.test_backup_executor import _FreshInputs, _InboundStore, _Remote, _State
from tests.application.terminology_sync.test_mixed_recovery import MixedBackup
from tests.paratranz.test_terms_service import _response
from transbridge.ai_translator.term_formats import TermEntry
from transbridge.application.ports.paratranz import ExternalServiceCategory, ExternalServiceError
from transbridge.application.ports.paratranz_terms import (
    ParaTranzTerm,
    ParaTranzTermWriteResult,
    TermWriteOperation,
    TermWriteStatus,
)
from transbridge.application.terminology_sync.execution_models import TerminologySyncItemStatus
from transbridge.application.terminology_sync.executor import ExecuteTerminologyBackupRequest, TerminologyBackupExecutor
from transbridge.application.terminology_sync.models import (
    TerminologySyncMode,
    TerminologySyncOutcome,
    TerminologySyncRunOutcome,
    TerminologySyncTombstone,
)
from transbridge.application.terminology_sync.planner import TerminologySyncPlanner
from transbridge.application.terminology_sync.use_case import (
    AuthorizedTerminologySyncPlan,
    TerminologySyncPlanStaleError,
)
from transbridge.paratranz.terms_service import ParaTranzTermsService
from transbridge.persistence.terminology import SqliteTerminologyRepository


class BidirectionalRun:
    def __init__(self, repository: SqliteTerminologyRepository) -> None:
        self.remote = MixedBackup()
        self.remote.terms.append(ParaTranzTerm(99, TermEntry("East", "东", "paratranz"), "r1", "e" * 64))
        inputs = self.remote.inputs
        self.line = inputs.line
        self.inputs = replace(
            inputs,
            profile=replace(
                inputs.profile, revision=self.line.profile_revision, mode=TerminologySyncMode.BIDIRECTIONAL
            ),
        )
        self.snapshot_digest = "a" * 64
        self.state = repository.sync_state
        self.state.activate_line(self.line, self.inputs.profile)
        self.store = repository.inbound_reviews
        self.executor = TerminologyBackupExecutor(self.remote, self.state, self, inbound_store=self.store)
        self.plan = TerminologySyncPlanner().plan(self.load_for_plan(""))
        self.authorized = AuthorizedTerminologySyncPlan(self.plan, "owner", "CONFIRMED")

    def load_for_plan(self, plan_hash):
        snapshot = replace(
            self.inputs.remote_snapshot,
            items=tuple(self.remote.terms),
            observed_digest=self.snapshot_digest,
        )
        return replace(
            self.inputs,
            remote_snapshot=snapshot,
            baseline=self.state.get_baseline(self.line.line_id),
            item_links=self.state.list_item_links(self.line.line_id).items,
        )

    def inbound_sets(self):
        return self.store.list_change_sets(self.line.project_id, self.line.variant_id)

    def first_attempt(self):
        first = self.executor.execute(ExecuteTerminologyBackupRequest(self.authorized, "first"))
        assert first.reconcile_required and first.retry_token is not None
        assert {item.code for item in first.outcomes} == {
            "REMOTE_CONFIRMED",
            "REMOTE_TIMEOUT",
            "REMOTE_CONFLICT",
            "NO_REMOTE_WRITE",
        }
        self.snapshot_digest = "c" * 64
        return first.retry_token

    def reconcile(self, token):
        checked = self.executor.reconcile(ExecuteTerminologyBackupRequest(self.authorized, "check", retry_token=token))
        assert checked.partial and not checked.reconcile_required and checked.retry_token is not None
        assert {item.status for item in checked.outcomes} == {
            TerminologySyncItemStatus.RECONCILED,
            TerminologySyncItemStatus.FAILED,
        }
        assert len(self.remote.calls) == 3
        return ExecuteTerminologyBackupRequest(self.authorized, "retry", retry_token=checked.retry_token)


@pytest.fixture
def sync(tmp_path: Path):
    with closing(SqliteTerminologyRepository.open(str(tmp_path), "project-1")) as repository:
        yield BidirectionalRun(repository)


def test_retry_commits_only_failed_write_and_keeps_original_inbound_facts(sync: BidirectionalRun) -> None:
    token = sync.first_attempt()
    (original,) = sync.inbound_sets()
    assert original.plan_hash == sync.plan.plan_hash
    assert original.source_run_id == "first" and original.source_run_outcome is TerminologySyncRunOutcome.UNKNOWN
    assert original.baseline_revision is None and original.remote_snapshot_digest == "a" * 64
    (incoming,) = original.items
    assert incoming.remote_id == 99 and incoming.remote_revision == "r1"
    assert incoming.remote_observed_digest == "e" * 64 and incoming.remote.translation == "东"
    review = sync.store.get_review_state(original.change_set_id)
    calls = sync.remote.calls.copy()
    retry = sync.reconcile(token)
    line_id = sync.line.line_id
    confirmed = sync.state.list_item_links(line_id).items
    assert len(confirmed) == 2
    (failed,) = token.pending_outcomes
    assert {item.status for item in sync.state.list_outcomes("check").items} == {
        TerminologySyncOutcome.RECONCILED,
        TerminologySyncOutcome.FAILED,
    }

    result = sync.executor.execute(retry)

    assert not result.partial and result.retry_token is None
    assert sync.remote.calls == [*calls, calls[2]]
    assert sync.inbound_sets() == (original,)
    assert sync.store.get_review_state(original.change_set_id) == review
    baseline = sync.state.get_baseline(line_id)
    assert baseline.completed_run_id == "retry" and baseline.revision == 2
    assert baseline.remote_snapshot_digest == "c" * 64
    links = {item.item_id: item for item in sync.state.list_item_links(line_id).items}
    assert len(links) == 3 and all(links[item.item_id] == item for item in confirmed)
    assert links[failed.item_id].remote_id == 4
    assert links[failed.item_id].last_outcome is TerminologySyncOutcome.CONFIRMED
    outcomes = {item.item_id: item for item in sync.state.list_outcomes("retry").items}
    assert outcomes[failed.item_id].status is TerminologySyncOutcome.CONFIRMED
    assert outcomes[failed.item_id].code == "REMOTE_CONFIRMED"
    assert all(outcomes[item.item_id].code == "ALREADY_CONFIRMED" for item in confirmed)
    assert outcomes[incoming.item_id].code == "NO_REMOTE_WRITE"
    with pytest.raises(TerminologySyncPlanStaleError):
        sync.executor.execute(replace(retry, run_id="replay"))
    assert sync.remote.calls == [*calls, calls[2]]


@pytest.mark.parametrize(
    "change",
    [
        "edit",
        "revision",
        "digest",
        "removed",
        "added",
        "confirmed",
        "reconciled",
        "confirmed_revision",
        "reconciled_digest",
        "snapshot",
    ],
)
def test_remote_drift_blocks_retry_before_any_write(sync: BidirectionalRun, change: str) -> None:
    token = sync.first_attempt()
    original = sync.inbound_sets()
    terms = sync.remote.terms
    if change == "revision":
        # A fresh read to resolve the timeout cannot authorize a different inbound revision.
        terms[0] = replace(terms[0], server_revision="r2")
    retry = sync.reconcile(token)
    if change == "edit":
        terms[0] = replace(terms[0], entry=TermEntry("East", "东方", "paratranz"))
    elif change == "digest":
        terms[0] = replace(terms[0], observed_digest="d" * 64)
    elif change == "removed":
        terms.pop(0)
    elif change == "added":
        terms.append(ParaTranzTerm(100, TermEntry("Extra", "额外", "paratranz"), "r1", "f" * 64))
    elif change == "confirmed":
        terms.pop(1)
    elif change == "reconciled":
        terms[2] = replace(terms[2], entry=replace(terms[2].entry, translation="已改"))
    elif change == "confirmed_revision":
        terms[1] = replace(terms[1], server_revision="r2")
    elif change == "reconciled_digest":
        terms[2] = replace(terms[2], observed_digest="f" * 64)
    elif change == "snapshot":
        sync.snapshot_digest = "d" * 64

    with pytest.raises(TerminologySyncPlanStaleError):
        sync.executor.execute(retry)

    assert len(sync.remote.calls) == 3
    assert sync.inbound_sets() == original
    assert sync.state.get_baseline(sync.line.line_id).completed_run_id == "check"
    assert not sync.state.list_outcomes("retry").items


def test_direct_retries_accept_only_their_own_creates(sync: BidirectionalRun, monkeypatch: pytest.MonkeyPatch) -> None:
    create = sync.remote.create_term

    def confirm_one_per_attempt(project_id, write, *, cancellation=None):
        if not sync.remote.calls:
            # The adapter prefers a snapshot header on writes and a term field on list reads.
            api = MagicMock()
            record = {"id": 1, "term": write.entry.term, "translation": write.entry.translation, "revision": "term-1"}
            api.create_term.return_value = _response(
                dict(record, requestId="create-1"), headers={"X-Snapshot-Revision": "snapshot-1"}
            )
            api.list_terms.return_value = {"terms": [record]}
            service = ParaTranzTermsService(api)
            receipt = service.create_term(project_id, write)
            (listed,) = service.snapshot_terms(project_id).items
            assert receipt.server_revision == "snapshot-1" and listed.server_revision == "term-1"
            assert receipt.observed_digest != listed.observed_digest
            sync.remote.calls.append(write.entry.term)
            sync.remote.terms.append(listed)
            return receipt
        if len(sync.remote.calls) in {1, 2, 4}:
            sync.remote.calls.append(write.entry.term)
            raise ExternalServiceError(ExternalServiceCategory.CONFLICT, "write rejected")
        return create(project_id, write, cancellation=cancellation)

    monkeypatch.setattr(sync.remote, "create_term", confirm_one_per_attempt)
    first = sync.executor.execute(ExecuteTerminologyBackupRequest(sync.authorized, "partial"))
    assert first.partial and not first.reconcile_required and first.retry_token is not None
    (original,) = sync.inbound_sets()
    assert original.source_run_outcome is TerminologySyncRunOutcome.PARTIAL
    calls = sync.remote.calls.copy()
    sync.snapshot_digest = "b" * 64
    retry = ExecuteTerminologyBackupRequest(sync.authorized, "retry", retry_token=first.retry_token)

    second = sync.executor.execute(retry)
    assert second.partial and second.retry_token is not None
    assert sync.remote.calls == [*calls, *calls[1:]]
    assert sync.state.get_baseline(sync.line.line_id).remote_snapshot_digest == "b" * 64
    sync.snapshot_digest = "c" * 64
    last = sync.executor.execute(replace(retry, run_id="last", retry_token=second.retry_token))
    assert not last.partial and last.retry_token is None
    assert sync.remote.calls == [*calls, *calls[1:], calls[2]]
    assert sync.inbound_sets() == (original,)
    assert sync.state.get_baseline(sync.line.line_id).remote_snapshot_digest == "c" * 64


def test_retry_without_prior_success_never_resubmits_inbound_facts(sync: BidirectionalRun) -> None:
    inputs = sync.load_for_plan("")
    local = inputs.local_snapshot
    fresh = _FreshInputs(replace(inputs, local_snapshot=replace(local, decisions=local.decisions[:1])))
    plan = TerminologySyncPlanner().plan(fresh.value)
    authorized = AuthorizedTerminologySyncPlan(plan, "owner", "CONFIRMED")
    remote = _Remote(ExternalServiceError(ExternalServiceCategory.CONFLICT, "write rejected"))
    state, store = _State(), _InboundStore()
    executor = TerminologyBackupExecutor(remote, state, fresh, inbound_store=store)
    first = executor.execute(ExecuteTerminologyBackupRequest(authorized, "failed"))
    assert first.retry_token is not None and not first.retry_token.confirmed_item_ids
    (original,) = store.change_sets
    fresh.value = replace(fresh.value, baseline=state.commits[-1].baseline)
    remote.error = None

    retry = executor.execute(ExecuteTerminologyBackupRequest(authorized, "retry", retry_token=first.retry_token))

    assert not retry.partial and remote.create_calls == 2
    assert store.change_sets == [original]
    assert state.commits[-1].baseline.completed_run_id == "retry"


@pytest.mark.parametrize("reappeared", [False, True])
def test_retry_after_managed_update_and_delete(sync: BidirectionalRun, reappeared: bool) -> None:
    # Start a new plan with two durable links, a local-only term and the independent inbound term.
    sync.reconcile(sync.first_attempt())
    terms = sync.remote.terms
    _, updated, deleted = terms
    local = sync.inputs.local_snapshot
    decisions = tuple(
        replace(item, translation="修订") if item.original == updated.entry.term else item
        for item in local.decisions
        if item.original != deleted.entry.term
    )
    sync.inputs = replace(
        sync.inputs,
        local_snapshot=replace(local, version_id="v2", content_digest="edited", decisions=decisions),
    )
    plan = TerminologySyncPlanner().plan(sync.load_for_plan(""))
    authorized = AuthorizedTerminologySyncPlan(plan, "owner", "CONFIRMED")

    class Remote(_Remote):
        def update_term(self, project_id, write, *, cancellation=None):
            assert write.remote_id == updated.remote_id and terms[1] == updated
            terms[1] = replace(updated, entry=write.entry, observed_digest="f" * 64)
            return ParaTranzTermWriteResult(
                TermWriteOperation.UPDATE, updated.remote_id, None, "f" * 64, None, TermWriteStatus.CONFIRMED
            )

        def delete_term(self, project_id, remote_id, **kwargs):
            assert remote_id == deleted.remote_id
            terms.remove(deleted)
            return ParaTranzTermWriteResult(
                TermWriteOperation.DELETE, remote_id, None, None, None, TermWriteStatus.CONFIRMED
            )

    remote = Remote(ExternalServiceError(ExternalServiceCategory.CONFLICT, "write rejected"))
    executor = TerminologyBackupExecutor(remote, sync.state, sync, inbound_store=sync.store)
    first = executor.execute(ExecuteTerminologyBackupRequest(authorized, "edit"))
    assert first.retry_token is not None and len(first.retry_token.confirmed_item_ids) == 2
    original = sync.inbound_sets()
    remote.error = None
    sync.snapshot_digest = "d" * 64
    retry = ExecuteTerminologyBackupRequest(authorized, "edit-retry", retry_token=first.retry_token)
    if reappeared:
        terms.append(deleted)
        with pytest.raises(TerminologySyncPlanStaleError):
            executor.execute(retry)
        assert remote.create_calls == 1
    else:
        result = executor.execute(retry)
        assert not result.partial and remote.create_calls == 2
    assert sync.inbound_sets() == original
    links = {item.remote_id: item for item in sync.state.list_item_links(sync.line.line_id).items}
    assert links[updated.remote_id].remote_observed_digest == "f" * 64
    assert links[deleted.remote_id].tombstone is TerminologySyncTombstone.BOTH_DELETED
