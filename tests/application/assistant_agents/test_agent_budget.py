"""Verify durable accounting under concurrent admission, failures and late reports."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from threading import Barrier
from uuid import uuid4

import pytest

from transbridge.application.assistant_agents.budget import AgentLimits
from transbridge.application.assistant_agents.models import AgentRun, AgentTask
from transbridge.application.assistant_requests.agent_usage import (
    AgentUsage,
    recover_agent_usage,
    remaining_parent_tokens,
    require_active_run,
)
from transbridge.application.assistant_requests.models import (
    AssistantExecutionRef,
    Delegation,
    ExecutionDispatch,
    RequestError,
    RequestItem,
    UserRequest,
)
from transbridge.application.contracts import RequestContext
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.infra.llm_tool_calling import LlmTurn, run_tool_attempts
from transbridge.infra.llm_usage import UsageAttempt


def _services(path):
    return build_persistence_v2_services(
        path, id_factory=lambda: uuid4().hex, timestamp_factory=lambda: "2026-12-24T00:00:00Z"
    )


def _run(name):
    task = AgentTask("Read", ("item",), ("read_entries",))
    return AgentRun("r", 1, f"dispatch-{name}", f"run-{name}", task, frozenset(task.tools))


def _dispatch(run, context):
    execution = AssistantExecutionRef(
        run.request_id, 1, run.task.item_ids, uuid4().hex, run.dispatch_id, "turn", context.session_id, "round"
    )
    return ExecutionDispatch(
        run.dispatch_id,
        execution,
        f"job-{run.run_id}",
        run.run_id,
        delegation=Delegation(f"batch-{run.run_id}", 1, "scope", run.task.goal, run.task.tools),
    )


@contextmanager
def _session(path):
    with closing(_services(path)) as services:
        assert services.gui_session_commands.create_and_activate("Inquiry", RequestContext("owner")).is_success
        context = RequestContext("owner", session_id=services.session_lifecycle.active.aggregate.ref.identity.value)
        service = services.gui_session_commands.assistant_requests
        request = UserRequest(
            "r",
            context.session_id,
            "Review",
            (RequestItem("item", "read"),),
            scope=(("owner_id", "owner"), ("session_id", context.session_id)),
            lease_epoch=1,
            work_round_id="round",
            dispatches=tuple(_dispatch(_run(name), context) for name in ("left", "right")),
        )
        service.transact(context, lambda state: state.update(requests=[request.to_dict()]))
        yield service, context


@pytest.fixture
def session(tmp_path):
    with _session(tmp_path / "v2") as value:
        yield value


def _attempt(*, retry_of=None):
    return UsageAttempt("openai", "test", "delegation", retry_of=retry_of)


def test_model_change_never_resets_parent_allowance_and_preserves_charge_identity(session):
    service, context = session
    runs = []
    for index, name in enumerate(("left", "right")):
        run = _run(name)
        runs.append(
            replace(
                run,
                task=replace(run.task, service_id=f"preset-{name}"),
                config_revision=index + 1,
                model_display_name=f"名称 {index}",
            )
        )

    def bind(state):
        for dispatch, run in zip(state["requests"][0]["dispatches"], runs, strict=True):
            dispatch["delegation"].update(
                service_id=run.task.service_id,
                config_revision=run.config_revision,
                model_display_name=run.model_display_name,
            )

    service.transact(context, bind)
    left, right = (AgentUsage(service, context, run, parent_tokens=20) for run in runs)
    left.reserve(UsageAttempt("openai", "model-left", "delegation"), 11, 4)
    assert right.remaining() == 5
    with pytest.raises(RequestError, match="AGENT_BUDGET_EXHAUSTED"):
        right.reserve(UsageAttempt("openai", "model-right", "delegation"), 5, 1)
    right.reserve(UsageAttempt("openai", "model-right", "delegation"), 4, 1)
    assert left.remaining() == right.remaining() == 0
    ledger = service.state(context)["agent_usage"]
    assert {(r["model"], r["service_id"], r["config_revision"], r["model_display_name"]) for r in ledger.values()} == {
        ("model-left", "preset-left", 1, "名称 0"),
        ("model-right", "preset-right", 2, "名称 1"),
    }


def test_two_batches_compete_for_last_parent_tokens_in_one_transaction(session):
    service, context = session
    ready = Barrier(2)

    def claim(name):
        usage = AgentUsage(service, context, _run(name), parent_tokens=20)
        assert usage.remaining() == 20
        ready.wait(timeout=5)
        try:
            usage.reserve(_attempt(), 12, 8)
        except RequestError as exc:
            return exc.code
        return "sent"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, ("left", "right")))
    assert sorted(results) == ["AGENT_BUDGET_EXHAUSTED", "sent"]
    state = service.state(context)
    assert len(state["agent_usage"]) == 1
    assert remaining_parent_tokens(state, "r", limit=20) == 0
    assert remaining_parent_tokens(state, "unrelated", limit=20) == 20


def test_lost_worker_keeps_charge_across_restart_and_late_report_only_corrects_difference(tmp_path):
    path = tmp_path / "v2"
    left = _run("left")
    attempt = _attempt()
    with _session(path) as (service, context):
        AgentUsage(service, context, left).reserve(attempt, 50, 20)
    with closing(_services(path)) as services:
        service = services.gui_session_commands.assistant_requests
        usage = AgentUsage(service, context, left, parent_tokens=100)
        assert usage.remaining() == 30
        state = service.transact(context, lambda s: recover_agent_usage(s, ["job-run-left"]))
        assert state["agent_usage"][attempt.attempt_id]["status"] == "reserved"
        state = service.transact(context, recover_agent_usage)
        row = state["agent_usage"][attempt.attempt_id]
        assert (row["status"], row["source"], row["charged_tokens"]) == ("settled", "estimated", 70)
        service.command(context, "r", "cancel", 1)
        with pytest.raises(RequestError, match="REQUEST_TERMINAL"):
            usage.reserve(_attempt(), 1, 1)
        attempt.observe({"prompt_tokens": 10, "completion_tokens": 0}, final=True)
        report = attempt.finish()
        usage.settle(report)
        usage.settle(report)
        usage.settle(replace(report, source="unknown", completeness="unknown"))
        state = service.state(context)
        assert remaining_parent_tokens(state, "r", limit=100) == 90
        assert state["agent_usage"][attempt.attempt_id]["source"] == "reported"
        assert state["requests"][0]["status"] == "stopping"


def test_request_recovery_interrupts_lost_run_and_does_not_settle_twice(session):
    service, context = session
    usage = AgentUsage(service, context, _run("left"))
    attempt = _attempt()
    usage.reserve(attempt, 30, 20)
    state = service.ensure_recovered(context)
    assert state["requests"][0]["dispatches"][0]["status"] == "interrupted"
    assert state["agent_usage"][attempt.attempt_id]["source"] == "estimated"
    assert remaining_parent_tokens(state, "r", limit=60) == 10
    with pytest.raises(RequestError, match="TURN_LEASE_STALE"):
        usage.reserve(_attempt(), 1, 1)
    attempt.observe({"prompt_tokens": 20, "completion_tokens": 5}, final=True)
    usage.settle(attempt.finish())
    assert remaining_parent_tokens(service.ensure_recovered(context), "r", limit=60) == 35


def test_failed_reservation_prevents_provider_access_and_does_not_spend(session, monkeypatch):
    service, context = session
    usage = AgentUsage(service, context, _run("left"), parent_tokens=20)

    def fail(ref, actor, update, **kwargs):
        candidate = update(service.lifecycle.read_session(ref, actor))
        assert remaining_parent_tokens(candidate.assistant_data(), "r", limit=20) == 0
        raise OSError("disk full")

    monkeypatch.setattr(service.lifecycle, "transact", fail)

    @contextmanager
    def permit(attempt):
        usage.reserve(attempt, 12, 8)
        yield

    with pytest.raises(OSError, match="disk full"):
        run_tool_attempts(
            provider="openai",
            model="test",
            purpose="delegation",
            usage_callback=usage.settle,
            send_permit=permit,
            send=lambda _: pytest.fail("uncommitted reservation sent"),
            prepare_retry=lambda _: pytest.fail("persistence failure retried"),
        )
    assert usage.remaining() == 20
    assert "agent_usage" not in service.state(context)


def test_partial_report_keeps_reservation_and_compatibility_retry_is_counted_once(session):
    service, context = session
    limits = AgentLimits(tokens=40, rounds=1)
    usage = AgentUsage(service, context, _run("left"), limits=limits)
    attempts = []

    @contextmanager
    def permit(attempt):
        usage.reserve(attempt, 12, 8)
        yield

    def send(attempt):
        attempts.append(attempt)
        if attempt.retry_of is None:
            attempt.observe({"prompt_tokens": 10})
            raise ValueError("unsupported")
        assert usage.remaining() == 0
        attempt.observe({"prompt_tokens": 8, "completion_tokens": 4}, final=True)
        return LlmTurn(text="ok")

    turn = run_tool_attempts(
        provider="openai",
        model="test",
        purpose="delegation",
        usage_callback=usage.settle,
        send_permit=permit,
        send=send,
        prepare_retry=lambda _: "usage_parameter_unsupported",
    )
    assert turn.text == "ok"
    assert usage.remaining() == 8
    first, retry = attempts
    ledger = service.state(context)["agent_usage"]
    assert ledger[first.attempt_id]["source"] == "estimated"
    assert ledger[retry.attempt_id]["retry_of"] == first.attempt_id
    with pytest.raises(RequestError, match="AGENT_BUDGET_EXHAUSTED"):
        usage.reserve(_attempt(), 1, 1)
    with pytest.raises(RequestError, match="COMMAND_PAYLOAD_CONFLICT"):
        usage.reserve(retry, 1, 1)
    with pytest.raises(RequestError, match="REQUEST_SCOPE_MISMATCH"):
        AgentUsage(service, context, _run("right")).settle(turn.usage)
    with pytest.raises(RequestError, match="COMMAND_PAYLOAD_CONFLICT"):
        usage.release_unsent(first.attempt_id)


def test_only_confirmed_unsent_attempt_can_be_released_and_cannot_be_reused(session):
    service, context = session
    usage = AgentUsage(service, context, _run("left"), limits=AgentLimits(tokens=10, rounds=1))
    attempt = _attempt()
    with pytest.raises(RequestError, match="REQUEST_PROTOCOL_INVALID"):
        usage.reserve(attempt, 1, 0)
    usage.reserve(attempt, 3, 7)
    assert usage.remaining() == 0
    usage.release_unsent(attempt.attempt_id)
    usage.release_unsent(attempt.attempt_id)
    assert usage.remaining() == 10
    with pytest.raises(RequestError, match="COMMAND_PAYLOAD_CONFLICT"):
        usage.reserve(attempt, 3, 7)
    usage.reserve(_attempt(), 3, 7)
    assert usage.remaining() == 0


@pytest.mark.parametrize("control", ["paused", "cancelled"])
def test_independent_child_controls_do_not_block_sibling_and_parent_pause_blocks_both(session, control):
    service, context = session
    left = AgentUsage(service, context, _run("left"))
    right = AgentUsage(service, context, _run("right"))
    service.transact(context, lambda state: state.update(agent_controls={"run-left": {control: True}}))
    with pytest.raises(RequestError):
        left.reserve(_attempt(), 1, 1)
    service.command(context, "r", "pause", 1)
    with pytest.raises(RequestError, match="REQUEST_PAUSED"):
        right.reserve(_attempt(), 1, 1)
    service.command(context, "r", "resume", 1)
    right.reserve(_attempt(), 1, 1)
    with pytest.raises(RequestError):
        left.reserve(_attempt(), 1, 1)


def test_stale_dispatch_authority_is_rejected_at_admission_but_previous_revision_may_settle(session):
    service, context = session
    run = _run("left")
    usage = AgentUsage(service, context, run, parent_tokens=30)
    attempt = _attempt()
    usage.reserve(attempt, 10, 10)
    state = service.state(context)
    with pytest.raises(RequestError, match="REQUEST_SCOPE_MISMATCH"):
        require_active_run(service, replace(context, owner_id="other"), state, run)
    with pytest.raises(RequestError, match="REQUEST_SCOPE_MISMATCH"):
        require_active_run(service, context, state, replace(run, run_id="run-right"))
    service.update_request(context, "r", lambda r: replace(r, lease_epoch=r.lease_epoch + 1))
    with pytest.raises(RequestError, match="TURN_LEASE_STALE"):
        usage.reserve(_attempt(), 1, 1)
    service.command(context, "r", "amend", 1, source_message_id="new")
    with pytest.raises(RequestError, match="REQUEST_REVISION_CONFLICT"):
        usage.reserve(_attempt(), 1, 1)
    attempt.observe({"prompt_tokens": 8, "completion_tokens": 1}, final=True)
    usage.settle(attempt.finish())
    state = service.state(context)
    assert state["requests"][0]["revision"] == 2
    assert remaining_parent_tokens(state, "r", limit=30) == 21
