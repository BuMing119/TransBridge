"""Use the real action queue, planning, recovery and draft services, with a synthetic ParaTranz peer."""

from contextlib import closing
from dataclasses import replace
import json
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

from tests.application.terminology_sync import test_draft_import as draft
from tests.application.terminology_sync.test_h4_bidirectional_retry import BidirectionalRun
from tests.application.terminology_sync.test_service import _Contexts
from tests.application.terminology_sync.test_task_failure_feedback import runtime_service
from transbridge.application.contracts import RequestContext
from transbridge.application.mod_tasks.queue import Job, Scope, TaskQueue
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.tasks.backends import CallbackThreadBackend
from transbridge.application.terminology_sync.draft_import import InboundDraftImportService
from transbridge.application.terminology_sync.inbound_service import DurableTerminologyInboundService
from transbridge.application.terminology_sync.service import TerminologySyncApplicationService
from transbridge.application.terminology_sync.use_case import TerminologySyncPlanningUseCase
from transbridge.bootstrap.terminology import _ProductionInboundApplication
from transbridge.bootstrap.terminology_review import RequestManualActor
from transbridge.desktop_actions import catalog, term_sync
from transbridge.persistence.terminology import SqliteTerminologyRepository


class _Run:
    request = RequestContext("gui:test", permissions=frozenset({"gui"}), metadata=(("entrypoint", "gui"),))

    def __init__(self, queue, service, launch="launch-one", *, tasks=None):
        self.queue = queue
        self.tasks = tasks or SimpleNamespace(list=lambda _owner: ())
        self.scope = Scope(("workbench", launch), ("project-1", "variant-1"), 1, None)
        self.context = RequestContext("workbench", project_id="project-1", variant_id="variant-1", session_id=launch)
        self.app = SimpleNamespace(
            config=SimpleNamespace(base_url="https://paratranz.cn", user_id=7, token="hidden-value"),
            terminology_sync_service_factory=SimpleNamespace(sync_service_for=lambda context: service),
            request_context=self.context,
        )

    def check(self):
        pass

    def cancelled(self):
        return False

    require_editable = check

    def execution(self):
        return self.app

    def ui(self, callback):
        return callback(self.app)

    def progress(self, text):
        self.queue.progress(self.current, text)

    def previous(self, identifier, action):
        return self.queue.previous(self.scope, identifier, (action,))

    def consume(self, identifier, action):
        return self.queue.previous(self.scope, identifier, (action,), consume=True)

    def call(self, operation, identifier, *, error=None, **params):
        job = Job(self.scope, identifier, "terms." + operation)
        self.current = job
        self.queue.start(job, params, lambda _job: self, self.check, operations=catalog)
        deadline = monotonic() + 10
        while (result := self.queue.status(self.scope, identifier))["status"] == "running":
            assert monotonic() < deadline
            sleep(0.005)
        serialized = json.dumps(result)
        assert self.context.session_id not in serialized and self.app.config.token not in serialized
        assert "retry_token" not in serialized and "signature" not in serialized
        if error:
            assert result["status"] == "failed" and result["error"]["code"] == error, result
            return result["error"]
        assert result["status"] == "completed", result
        return result["result"]


class _Mapping(_Contexts):
    replaced = False

    def preflight(self, context, mode):
        current = super().preflight(context, mode)
        if self.replaced:
            return current
        return replace(current, available=False, mapping_status="variant_mapping_conflict")

    def activate_mapping(self, context, mode, *, expected, replace_existing):
        assert replace_existing and expected.target == self.target
        self.replaced = True
        return self.preflight(context, mode)


def test_replace_mapping_only_after_exact_preflight_and_user_approval():
    mappings = _Mapping()
    service = TerminologySyncApplicationService(contexts=mappings, planning=None, tasks=None, runtime=None)
    with closing(TaskQueue()) as queue:
        run = _Run(queue, service)
        facts = run.call("preflight", "preview", mode="backup")
        assert facts["can_activate"] and facts["requires_replacement"]
        with pytest.raises(TaskError):
            run.call("activate_mapping", "unconfirmed", preflight_task_id="preview", confirmed=False)
        mappings.target = replace(mappings.target, remote_project_id=999)
        run.call(
            "activate_mapping",
            "stale",
            error="STALE_TERMINOLOGY_SYNC_PLAN",
            preflight_task_id="preview",
            confirmed=True,
        )
        assert not mappings.replaced
        preview = run.call("preflight", "fresh", mode="backup")
        assert preview["target"]["remote_project_id"] == 999
        assert run.call("activate_mapping", "activate", preflight_task_id="fresh", confirmed=True)["available"]
        assert mappings.replaced
        run.call("activate_mapping", "replay", error="TASK_CONSUMED", preflight_task_id="fresh", confirmed=True)


@pytest.fixture
def workflow(tmp_path):
    with closing(SqliteTerminologyRepository.open(str(tmp_path), "project-1")) as repo, closing(TaskQueue()) as queue:
        sync = BidirectionalRun(repo)
        runtime, _, _, entrypoint, _, _ = runtime_service(sync.executor, sync.plan)
        with closing(runtime):
            contexts = _Contexts()
            contexts.target = sync.line.target
            service = TerminologySyncApplicationService(
                contexts=contexts,
                planning=TerminologySyncPlanningUseCase(SimpleNamespace(load=lambda _request: sync.load_for_plan(""))),
                tasks=entrypoint,
                runtime=runtime,
                bidirectional_tasks=entrypoint,
                inbound=DurableTerminologyInboundService(sync.store, importer=None),
            )
            yield sync, _Run(queue, service, tasks=runtime), _Run(queue, service, "launch-two", tasks=runtime)


def test_bidirectional_execution_progress_unknown_reconciliation_and_safe_retry(workflow, monkeypatch):
    sync, run, other = workflow
    plan = run.call("plan", "preview", mode="bidirectional", limit=2)
    assert plan["total"] == 4 and len(plan["items"]) == 2
    second = run.call("plan_page", "next", plan_task_id="preview", cursor=plan["next_cursor"])
    assert second["next_cursor"] is None and len(second["items"]) == 2
    other.call("confirm", "other", error="TASK_NOT_FOUND", plan_task_id="preview", confirmed=True)
    with pytest.raises(TaskError):
        run.call("execute", "unconfirmed", plan_task_id="preview", confirmation_token={})
    run.call("confirm", "allow", plan_task_id="preview", confirmed=True)
    assert not sync.remote.calls
    job = run.call("execute", "execute", confirmation_task_id="allow")
    run.call("execute", "replay", error="TASK_CONSUMED", confirmation_task_id="allow")
    calls = sync.remote.calls.copy()
    assert len(calls) == 3
    other.call("status", "foreign", error="owner_mismatch", **job)
    first = run.call("status", "status", **job, limit=1)
    assert first["terminal"] and first["reconcile_required"] and not first["can_retry"]
    assert first["progress"] == {"current": 4, "total": 4}
    rest = run.call("status", "rest", **job, offset=first["next_offset"])
    assert {row["status"] for row in first["items"] + rest["items"]} == {"unknown", "skipped", "succeeded", "failed"}
    run.call("retry", "too-soon", error="TERMINOLOGY_SYNC_FAILED", confirmed=True, **job)
    sync.snapshot_digest = "c" * 64
    checked = run.call("reconcile", "check", **job)
    check_status = run.call("status", "checked", **checked)
    assert check_status["can_retry"] and not check_status["reconcile_required"] and sync.remote.calls == calls
    delayed = []
    monkeypatch.setattr(CallbackThreadBackend, "start", lambda _backend, _run, work: delayed.append(work))
    retry = run.call("retry", "retry", confirmed=True, **checked)
    run.call("retry", "overlap", confirmed=True, **checked, error="BUSY")
    run.call("activate_mapping", "blocked", confirmed=True, preflight_task_id="unrelated", error="BUSY")
    assert len(delayed) == 1
    delayed.pop()()
    last = run.call("status", "finished", **retry)
    assert last["state"] == "completed" and not last["partial"]
    assert sync.remote.calls == [*calls, calls[2]]
    inbound = run.call("inbound", "inbound")
    assert inbound["total"] == 1
    inbound_id = inbound["change_sets"][0]["change_set_id"]
    incoming = run.call("inbound_get", "incoming", change_set_id=inbound_id)
    assert incoming["items"][0]["remote"]["translation"] == "东"
    assert incoming["source_run_id"] == job["run_id"]


def test_status_recovers_only_this_launchs_jobs_without_replaying_writes(workflow):
    sync, run, other = workflow
    run.call("plan", "preview", mode="bidirectional")
    run.call("confirm", "allow", plan_task_id="preview", confirmed=True)
    job = run.call("execute", "execute", confirmation_task_id="allow")
    calls = sync.remote.calls.copy()
    initial = run.call("status", "only")
    assert initial["reconcile_required"] and initial["job_id"] == job["job_id"]
    unknown = next(row for row in initial["items"] if row["status"] == "unknown")
    assert "远端写入结果未知" in unknown["reason"] and "不能重试" in unknown["reason"]
    assert run.call("status", "by-job", job_id=job["job_id"]) == initial
    assert run.call("status", "by-run", run_id=job["run_id"]) == initial
    assert other.call("status", "empty") == {"jobs": [], "total": 0, "next_offset": None}
    other.call("status", "foreign", job_id=job["job_id"], error="job_not_found")
    with pytest.raises(TaskError):
        run.call("retry", "missing-id", confirmed=True, job_id=job["job_id"])
    with pytest.raises(TaskError):
        run.call("reconcile", "missing-id", run_id=job["run_id"])
    sync.snapshot_digest = "c" * 64
    checked = run.call("reconcile", "check", **job)
    page = run.call("status", "first-page", limit=1)
    assert page["total"] == 2 and page["next_offset"] == 1
    second = run.call("status", "second-page", offset=page["next_offset"])
    assert {row["run_id"] for row in page["jobs"] + second["jobs"]} == {job["run_id"], checked["run_id"]}
    assert run.call("status", "select", job_id=checked["job_id"])["can_retry"]
    assert sync.remote.calls == calls


def test_changed_account_or_remote_snapshot_invalidates_confirmation(workflow):
    sync, run, _ = workflow
    run.call("plan", "preview", mode="bidirectional")
    run.app.config.credential_generation = object()
    run.call("confirm", "stale", error="ACCOUNT_CHANGED", plan_task_id="preview", confirmed=True)
    run.call("plan", "fresh", mode="bidirectional")
    run.call("confirm", "allow", plan_task_id="fresh", confirmed=True)
    sync.snapshot_digest = "d" * 64
    run.call("execute", "changed", error="STALE_TERMINOLOGY_SYNC_PLAN", confirmation_task_id="allow")
    assert not sync.remote.calls


def test_credentials_changed_during_remote_recheck_prevent_dispatch(workflow, monkeypatch):
    sync, run, _ = workflow
    run.call("plan", "preview", mode="bidirectional")
    run.call("confirm", "allow", plan_task_id="preview", confirmed=True)
    original = sync.load_for_plan

    def switch_account(plan_hash):
        run.app.config.credential_generation = object()
        return original(plan_hash)

    monkeypatch.setattr(sync, "load_for_plan", switch_account)
    run.call("execute", "changed", error="ACCOUNT_CHANGED", confirmation_task_id="allow")
    assert not sync.remote.calls


def test_failed_job_diagnostics_do_not_reveal_session_or_credentials(workflow, monkeypatch):
    sync, run, _ = workflow
    run.call("plan", "preview", mode="bidirectional")
    run.call("confirm", "allow", plan_task_id="preview", confirmed=True)

    def fail(_request):
        raise RuntimeError(f"unavailable for {run.app.config.token} ({run.context.session_id})")

    monkeypatch.setattr(sync.executor, "execute", fail)
    job = run.call("execute", "execute", confirmation_task_id="allow")
    old_token, run.app.config.token = run.app.config.token, "new-value"
    snapshot = run.call("status", "status", **job)
    assert snapshot["state"] == "failed" and snapshot["failure"]["code"] == "TERMINOLOGY_SYNC_FAILED"
    assert old_token not in json.dumps(snapshot)
    assert not snapshot["can_retry"]


def test_plan_failure_hides_the_original_credential_after_an_account_switch(workflow, monkeypatch):
    sync, run, _ = workflow
    old_token = run.app.config.token

    def fail(_hash):
        run.app.config.token = "new-value"
        raise RuntimeError(f"unavailable for {old_token} ({run.context.session_id})")

    monkeypatch.setattr(sync, "load_for_plan", fail)
    failure = run.call("plan", "preview", mode="bidirectional", error="TERMINOLOGY_SYNC_FAILED")
    assert old_token not in json.dumps(failure)


def test_revocation_before_job_registration_prevents_remote_requests(workflow, monkeypatch):
    sync, run, _ = workflow
    run.call("plan", "preview", mode="bidirectional")
    run.call("confirm", "allow", plan_task_id="preview", confirmed=True)
    monkeypatch.setattr(run, "cancelled", lambda: True)
    job = run.call("execute", "execute", confirmation_task_id="allow")
    assert run.call("status", "status", **job)["state"] == "cancelled"
    assert not sync.remote.calls and not sync.inbound_sets()


def test_revocation_stops_later_writes_and_keeps_remote_commit_evidence(workflow, monkeypatch):
    sync, run, other = workflow
    run.call("plan", "preview", mode="bidirectional")
    run.call("confirm", "allow", plan_task_id="preview", confirmed=True)
    original = sync.remote.create_term

    def revoke_during_write(project_id, write, *, cancellation):
        result = original(project_id, write, cancellation=cancellation)
        term_sync.revoke(other.context.session_id, run.tasks, run.scope.project)
        assert not cancellation.is_cancelled
        term_sync.revoke(run.context.session_id, run.tasks, run.scope.project)
        return result

    monkeypatch.setattr(sync.remote, "create_term", revoke_during_write)
    job = run.call("execute", "execute", confirmation_task_id="allow")
    status = run.call("status", "status", **job)
    assert status["state"] == "cancelled" and len(sync.remote.calls) == 1
    assert {item["status"] for item in status["items"]} == {"succeeded", "cancelled"}
    assert len(sync.state.list_item_links(sync.line.line_id).items) == 1


@pytest.mark.parametrize("count", [3, 101])
def test_inbound_explicit_decisions_only_update_the_local_audited_draft(count):
    changes = draft._change_set(*(["add"] * count))
    _, store, transactions, state = draft._service(changes)
    importer = InboundDraftImportService(store, transactions, state, RequestManualActor(), draft._Clock(), draft._Ids())
    reader = SimpleNamespace(read_line=lambda _conn, project, variant: state.current_line(project, variant))
    inbound = _ProductionInboundApplication(
        store, transactions, reader, DurableTerminologyInboundService(store, importer)
    )
    service = TerminologySyncApplicationService(contexts=None, planning=None, tasks=None, runtime=None, inbound=inbound)
    with closing(TaskQueue()) as queue:
        run = _Run(queue, service)
        args = {"change_set_id": changes.change_set_id}
        page = run.call("inbound_get", "read", limit=1, **args)
        assert page["next_offset"] == 1 and page["total"] == count
        choices = [{"item_id": item.item_id, "decision": "accept"} for item in changes.items]
        choices[1]["decision"] = "reject"
        choices[2].update(decision="edit", translation="新盾")
        preview = run.call("inbound_preview", "review", **args, choices=choices)
        assert preview["committable"] and len(preview["changes"]) == count
        with pytest.raises(TaskError):
            run.call("inbound_commit", "unconfirmed", preview_task_id="review")
        assert not transactions.value and not store.review.dispositions
        committed = run.call("inbound_commit", "draft", preview_task_id="review", confirmed=True)
        assert committed["review_status"] == "reviewed" and not committed["published"]
        assert transactions.create_count == 1 and not state.decisions
        assert len(transactions.value.decisions) == count - 1
        assert len(store.review.dispositions) == count and store.review.revision == 1
        assert {item.translation for item in transactions.value.decisions} == {"盾", "新盾"}
        assert {item.actor for item in store.review.dispositions} == {run.request.owner_id}
        run.call("inbound_commit", "again", preview_task_id="review", confirmed=True, error="TASK_CONSUMED")
