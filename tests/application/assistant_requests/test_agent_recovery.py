# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exercise the crash boundary between durable material and the request's terminal event."""

from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from tests.application.assistant_agents.test_agent_budget import _attempt, _run, _services, _session
from transbridge.application.assistant_agents.models import AgentResult
from transbridge.application.assistant_requests.agent_recovery import stage_agent_result
from transbridge.application.assistant_requests.agent_results import (
    agent_index,
    publish_result,
    verified_material,
    verify_findings,
)
from transbridge.application.assistant_requests.agent_usage import AgentUsage
from transbridge.application.assistant_requests.deletion import RequestDeletionCoordinator
from transbridge.application.assistant_requests.models import RequestError
from transbridge.application.assistant_requests.scheduler import ready_item_ids
from transbridge.application.contracts import JobRef, RequestContext
from transbridge.application.tasks import JobSnapshot, JobSpec, JobState, OwnerRef
from transbridge.persistence.assistant_attachment_cleanup import AssistantAttachmentCleanup


def _snapshot(context, run, state=JobState.COMPLETED):
    now = datetime.now(UTC)
    spec = JobSpec(
        "assistant.agent",
        run.dispatch_id,
        "scope",
        metadata=(
            ("assistant_delegation", "true"),
            ("assistant_dispatch_id", run.dispatch_id),
            ("assistant_request_id", run.request_id),
            ("assistant_request_revision", str(run.revision)),
        ),
    )
    return JobSnapshot(
        JobRef("job-" + run.run_id, context.owner_id, run.run_id),
        OwnerRef(context.owner_id, "smart-assistant", session_id=context.session_id),
        spec,
        state,
        2,
        8,
        now,
        now,
    )


def _result(run):
    evidence = {
        "evidence_id": "row",
        "request_id": run.request_id,
        "revision": run.revision,
        "dispatch_id": run.dispatch_id,
        "run_id": run.run_id,
        "attempt_id": "attempt",
    }
    reader = SimpleNamespace(
        evidence=lambda ids: [evidence],
        coverage=lambda: {"total": 1, "complete": 1, "partial": 0, "unread": 0},
    )
    return verify_findings(run, reader, {"findings": [{"reason": "reviewed", "evidence_ids": ["row"]}], "gaps": []})


def _exit_before_publication(path):
    with _session(path) as (service, context):
        service.agent_runtime = SimpleNamespace(authorized=lambda *_: True)
        left, right = _run("left"), _run("right")
        publish_result(service, context, right, _snapshot(context, right, JobState.FAILED), AgentResult("failed"))
        AgentUsage(service, context, left).reserve(_attempt(), 10, 5)
        assert stage_agent_result(service, context, left, _snapshot(context, left), _result(left))
        print(context.session_id, flush=True)
        os._exit(47)


def test_process_exit_preserves_verified_material_and_charges_attempt_once(tmp_path):
    path = tmp_path / "v2"
    process = subprocess.run(
        [sys.executable, "-B", "-m", "tests.application.assistant_requests.test_agent_recovery", str(path)],
        cwd=Path(__file__).resolve().parents[3],
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert process.returncode == 47, process.stderr
    context = RequestContext("owner", session_id=process.stdout.strip().splitlines()[-1])
    with closing(_services(path)) as services:
        service = services.gui_session_commands.assistant_requests
        service.agent_runtime = SimpleNamespace(authorized=lambda *_: True)
        state = service.state(context)
        staged = state["pending_agent_results"]["run-left"]
        assert staged["path"] in AssistantAttachmentCleanup(path).collect().referenced
        assert ready_item_ids(service.requests(state)[0]) == ()
        assert "run-left" not in state["agent_results"]
        with pytest.raises(RequestError) as error:
            verified_material(service, context, "r", "run-left", 8)
        assert error.value.code == "REQUEST_STATE_CHANGED"

        recovered = service.ensure_recovered(context)
        assert "pending_agent_results" not in recovered
        request = service.requests(recovered)[0]
        assert [d.status for d in request.dispatches] == ["completed", "failed"]
        assert request.dispatches[0].delegation.result_ref == staged["path"]
        assert ready_item_ids(request) == ("item",)
        assert agent_index(request, recovered)[0]["count"] == 1
        assert "template" not in agent_index(request, recovered)[0]
        [charge] = recovered["agent_usage"].values()
        assert (charge["status"], charge["source"], charge["charged_tokens"]) == ("settled", "estimated", 15)
        result = verified_material(service, context, "r", "run-left", 8)
        assert result["findings"] == list(_result(_run("left")).findings)
        left = _run("left")
        publish_result(service, context, left, _snapshot(context, left, JobState.FAILED), None)
        assert service.ensure_recovered(context) == recovered


@pytest.fixture
def session(tmp_path):
    with _session(tmp_path / "v2") as (service, context):
        service.agent_runtime = SimpleNamespace(authorized=lambda *_: True)
        yield service, context


def test_concurrent_check_timeline_projects_only_changed_dispatch_and_persisted_status(session):
    from transbridge.application.assistant_requests.journal import read_events

    service, context = session
    failed, done = _run("left"), _run("right")
    result = AgentResult("failed", gaps=("网络连接中断，检查未完成。",), failure="network")
    publish_result(service, context, failed, _snapshot(context, failed, JobState.FAILED), result)
    publish_result(service, context, done, _snapshot(context, done), _result(done))
    state = service.state(context)
    events = read_events(state, request_id="r")["events"]
    outcomes = [event["checks"] for event in events if event["operation"] == "agent.terminal"]
    assert outcomes == [[{"goal": "Read", "status": "failed"}], [{"goal": "Read", "status": "completed"}]]
    assert all("checks" not in event for event in state["lifecycle_events"])
    assert verified_material(service, context, "r", failed.run_id, 8)["failure"] == "network"


def test_publication_retry_uses_the_first_outcome(session, monkeypatch):
    service, context = session
    run = _run("left")
    snapshot = _snapshot(context, run)
    transact = service.transact

    def fail_publication(*args, **kwargs):
        if "artifact_refs" not in kwargs:
            raise OSError("terminal commit failed")
        return transact(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(service, "transact", fail_publication)
        with pytest.raises(OSError, match="terminal commit"):
            publish_result(service, context, run, snapshot, _result(run))
    staged = service.state(context)["pending_agent_results"][run.run_id]
    with monkeypatch.context() as patch:
        patch.setattr(service.transcript_store, "write_artifact", lambda *_: pytest.fail("rewrote receipt"))
        publish_result(service, context, run, replace(snapshot, sequence=9, state=JobState.FAILED), None)
    [request] = service.requests(service.state(context))
    dispatch = request.dispatches[0]
    assert (dispatch.status, dispatch.last_sequence, dispatch.delegation.result_ref) == ("completed", 8, staged["path"])


def test_failure_before_staging_leaves_only_a_cleanable_orphan(tmp_path, monkeypatch):
    root = tmp_path / "v2"
    with _session(root) as (service, context):
        run = _run("left")
        refs = []

        def fail_verification(session_id, ref):
            refs.append(ref)
            raise OSError("read back failed")

        with monkeypatch.context() as patch:
            patch.setattr(service.transcript_store, "read_artifact", fail_verification)
            with pytest.raises(RequestError) as error:
                publish_result(service, context, run, _snapshot(context, run), _result(run))
            assert error.value.code == "ARTIFACT_UNAVAILABLE"
        assert "pending_agent_results" not in service.state(context)
    assert AssistantAttachmentCleanup(root).collect(dry_run=False, quiescent=True).removed == (refs[0].path,)
    with closing(_services(root)) as services:
        service = services.gui_session_commands.assistant_requests
        [request] = service.requests(service.ensure_recovered(context))
        assert all(d.status == "interrupted" for d in request.dispatches)
        assert "user_interrupted" in request.pause_reasons and not ready_item_ids(request)


def test_callback_after_close_cannot_replace_the_saved_outcome(session):
    service, context = session
    run = _run("left")
    stage_agent_result(service, context, run, _snapshot(context, run), _result(run))
    before = service.state(context)
    service.close()
    with pytest.raises(RequestError) as error:
        publish_result(service, context, run, _snapshot(context, run, JobState.CANCELLED), None)
    assert error.value.code == "REQUEST_SERVICE_CLOSED"
    assert service.state(context) == before


def test_failed_reverification_retries_without_advancing_or_charging_again(session, monkeypatch):
    service, context = session
    run = _run("left")
    stage_agent_result(service, context, run, _snapshot(context, run), _result(run))
    before = service.state(context)

    def damaged(*args):
        raise OSError("missing result")

    with monkeypatch.context() as patch:
        patch.setattr(service.transcript_store, "read_artifact", damaged)
        with pytest.raises(RequestError) as error:
            service.ensure_recovered(context)
        assert error.value.code == "ARTIFACT_UNAVAILABLE"
    assert service.state(context) == before
    assert service.requests(service.ensure_recovered(context))[0].dispatches[0].status == "completed"


def test_recovery_rechecks_authorization_before_allowing_continuation(session):
    service, context = session
    for run in (_run("left"), _run("right")):
        stage_agent_result(service, context, run, _snapshot(context, run), _result(run))
    service.agent_runtime = None
    [request] = service.requests(service.ensure_recovered(context))
    assert request.pause_reasons == ("user_interrupted",)
    assert ready_item_ids(request) == ()
    with pytest.raises(RequestError) as error:
        verified_material(service, context, "r", "run-left", 8)
    assert error.value.code == "REQUEST_SCOPE_MISMATCH"


def test_published_receipt_cannot_be_rebound_to_a_new_selection(session):
    service, context = session
    run = _run("left")
    publish_result(service, context, run, _snapshot(context, run), _result(run))

    def tamper(state):
        state["requests"][0]["dispatches"][0]["delegation"]["scope_ref"] = "different"

    service.transact(context, tamper)
    with pytest.raises(RequestError) as error:
        verified_material(service, context, "r", run.run_id, 8)
    assert error.value.code == "REQUEST_SCOPE_MISMATCH"


@pytest.mark.parametrize("command", ["amend", "cancel", "delete", "stop"])
def test_stale_or_cancelled_outcomes_cannot_publish(session, command):
    service, context = session
    for run in (_run("left"), _run("right")):
        stage_agent_result(service, context, run, _snapshot(context, run), _result(run))
    if command == "delete":
        assert RequestDeletionCoordinator(service).prepare(context, command_id="remove").ready
    elif command == "stop":
        controls = {key: {"cancelled": True} for key in ("run-left", "run-right")}
        service.transact(context, lambda state: state.update(agent_controls=controls))
    else:
        service.command(context, "r", command, 1, source_message_id="m2")
    state = service.ensure_recovered(context)
    [request] = service.requests(state)
    assert "pending_agent_results" not in state and "agent_results" not in state
    assert all(d.status == "cancelled" and not d.delegation.result_ref for d in request.dispatches)
    assert "user_interrupted" not in request.pause_reasons


def test_advanced_options_survive_recovery_and_belong_only_to_their_run(session):
    service, context = session
    options = dict(service_id="test", config_revision=3, resumed_from="prior", model_display_name="精校")

    def configure(state):
        state["requests"][0]["dispatches"][0]["delegation"].update(options, resume_source="m1")

    service.transact(context, configure)
    run = _run("left")
    snapshot = _snapshot(context, run)
    with pytest.raises(RequestError) as error:
        stage_agent_result(service, context, run, snapshot, _result(run))
    assert error.value.code == "REQUEST_SCOPE_MISMATCH"
    run = replace(run, task=replace(run.task, service_id="test"), config_revision=3, model_display_name="精校")
    stage_agent_result(service, context, run, snapshot, _result(run))
    state = service.ensure_recovered(context)
    request = service.requests(state)[0]
    original, sibling = agent_index(request, state)
    assert all(getattr(request.dispatches[0].delegation, key) == value for key, value in options.items())
    assert original["resumed_from"] == "prior" and original["model_display_name"] == "精校"
    assert not {"service_id", "config_revision"}.intersection(original)
    assert not options.keys() & sibling.keys()


def test_receipt_requires_a_matching_terminal_and_verified_success(session):
    service, context = session
    run = _run("left")
    snapshot = _snapshot(context, run)
    for invalid in (
        replace(snapshot, state=JobState.RUNNING),
        replace(snapshot, owner=replace(snapshot.owner, session_id="other")),
        replace(snapshot, ref=replace(snapshot.ref, job_id="other")),
        replace(snapshot, specification=replace(snapshot.specification, metadata=())),
    ):
        with pytest.raises(RequestError) as error:
            stage_agent_result(service, context, run, invalid, _result(run))
        assert error.value.code == "REQUEST_SCOPE_MISMATCH"
    with pytest.raises(RequestError) as error:
        stage_agent_result(service, context, run, snapshot, None)
    assert error.value.code == "ARTIFACT_UNAVAILABLE"
    assert "pending_agent_results" not in service.state(context)


if __name__ == "__main__":
    _exit_before_publication(Path(sys.argv[1]))
