# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Review reads and user choices against protected v6 sessions and real artifacts."""

from dataclasses import replace
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from tests.application.assistant_agents.test_findings import material_for
from tests.application.assistant_requests.test_request_repository import _snapshot
from tests.conftest import make_entry
from transbridge.application.assistant_agents.models import AgentRun, AgentTask
from transbridge.application.assistant_agents.read_evidence import ReadEvidence
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.assistant_requests.agent_findings import (
    choose_suggestion,
    pending_choices,
    read_agent_findings,
    require_choice,
    resolve_suggestions,
    selected_refs,
)
from transbridge.application.assistant_requests.agent_results import verify_findings
from transbridge.application.assistant_requests.models import (
    AssistantExecutionRef,
    Delegation,
    ExecutionDispatch,
    ItemKind,
    RequestError,
    RequestItem,
    UserRequest,
)
from transbridge.bootstrap.persistence import build_persistence_v2_services

pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]


@pytest.mark.parametrize("target", ["valid", "missing", "foreign", "partial", "no_suggestion"])
def test_finish_preserves_verified_observations_without_invalid_edits(target):
    rows = [make_entry("a", "long text", "甲"), make_entry("b", "abc", "乙")]
    keys = tuple(row.identity for row in rows)
    scope = AgentScope(source_id="source", version="v1", keys=keys, read_batch=lambda _: rows, current=lambda: True)
    ledger = ReadEvidence(scope, request_id="r", revision=1, dispatch_id="d", run_id="run")
    task = AgentTask("review", ("i",), ("read_entries",))
    run = AgentRun("r", 1, "d", "run", task, frozenset(task.tools))
    observations = ledger.entries(keys, offset=0, limit=4 if target == "partial" else 10)
    ledger.confirm_delivery("attempt", observations)
    ids = [row["evidence_id"] for row in observations]
    proposal = {"reason": "双词对照", "suggestion": "丙", "evidence_ids": ids}
    if target != "missing":
        proposal["target_evidence_id"] = "other" if target == "foreign" else ids[0]
    if target == "no_suggestion":
        del proposal["suggestion"]
    result = verify_findings(run, ledger, {"findings": [proposal], "gaps": []})
    (finding,) = result.findings
    assert finding["reason"] == "双词对照" and finding["evidence_ids"] == ids
    if target == "valid":
        assert (
            result.status == "completed" and finding["suggestion"] == "丙" and finding["target_evidence_id"] == ids[0]
        )
    else:
        assert result.status == "partial" and result.gaps
        assert "suggestion" not in finding and "target_evidence_id" not in finding


def seed_findings(composed, *, execution=True, proposals=("剑", "刀")):
    _, service, context = composed
    rows = [make_entry(original="Sword", translation="甲")]
    scope = AgentScope(
        source_id="source", version="v1", keys=(rows[0].identity,), read_batch=lambda keys: rows, current=lambda: True
    )
    service.agent_runtime = SimpleNamespace(
        authorized=lambda _ctx, _r, d: d.delegation.scope_ref == "fixed",
        scope_for=lambda _ctx, _r: scope,
        edits_enabled=True,
    )
    dispatches, artifacts, results = [], [], {}
    for index, proposal in enumerate(proposals):
        run = f"run-{index}"
        material = material_for(rows, run=run, proposal=proposal)
        artifact = service.transcript_store.write_artifact(context.session_id, json.dumps(material).encode())
        artifacts.append(artifact)
        grant = Delegation("batch", 0, "fixed", f"调查 {index}", ("read_entries",), (), artifact.path)
        identity = material["dispatch_id"]
        binding = AssistantExecutionRef("r", 1, ("i",), f"attempt-{index}", identity, "turn", context.session_id)
        dispatches.append(ExecutionDispatch(identity, binding, f"job-{index}", run, "completed", 4, delegation=grant))
        results[run] = {"count": 1, "coverage": material["coverage"], "gaps": []}
    item = RequestItem("i", "检查", ItemKind.EXECUTION if execution else ItemKind.ANSWER)
    request = UserRequest("r", context.session_id, "检查", (item,), dispatches=tuple(dispatches))
    service.transact(
        context,
        lambda state: state.update(
            requests=[request.to_dict()],
            delegation_format=1,
            agent_results=results,
        ),
        artifact_refs=tuple(artifacts),
    )
    return rows


def test_read_only_request_presents_results_but_no_edit_or_choice(composed):
    services, service, context = composed
    rows = seed_findings(composed, execution=False)
    before = _snapshot(services, context)
    review = read_agent_findings(service, context, "r")
    assert len(review.coverage) == 2 and all(r["complete"] == 1 for r in review.coverage)
    assert not review.executable and all(row.conflict for row in review.suggestions)
    for operation in (choose_suggestion, resolve_suggestions):
        with pytest.raises(RequestError):
            operation(service, context, "r", review.suggestions[0].refs)
    assert _snapshot(services, context) == before and rows[0].translation == "甲"


def test_stopped_investigation_without_result_does_not_invalidate_new_verified_material(composed):
    _, service, context = composed
    seed_findings(composed)

    def interrupt_first(state):
        first = state["requests"][0]["dispatches"][0]
        first["status"] = "interrupted"
        first["delegation"]["result_ref"] = ""
        del state["agent_results"]["run-0"]

    service.transact(context, interrupt_first)
    review = read_agent_findings(service, context, "r")
    (candidate,) = review.suggestions
    assert review.gaps and not candidate.conflict
    assert resolve_suggestions(service, context, "r", candidate.refs, item_ids=("i",)) == (candidate,)


def test_unresolved_choice_only_defers_related_automatic_edits(composed):
    from transbridge.application.assistant_requests.scheduler import ready_item_ids

    _, service, context = composed
    seed_findings(composed)
    (original,) = service.requests(service.state(context))
    request = replace(original, items=(*original.items, RequestItem("answer", "说明", ItemKind.ANSWER)))
    assert ready_item_ids(pending_choices(service, context, request)) == ("answer",)
    assert service.requests(service.state(context)) == (original,)
    changed = []
    service.subscribe(changed.append)
    choose_suggestion(service, context, "r", read_agent_findings(service, context, "r").suggestions[0].refs)
    assert context.session_id in changed
    assert pending_choices(service, context, request) is request


def test_changes_in_user_choice_bind_the_confirmed_candidate_across_restart(composed):
    services, service, context = composed
    rows = seed_findings(composed)
    sword, knife = read_agent_findings(service, context, "r").suggestions
    with pytest.raises(RequestError, match="分歧"):
        resolve_suggestions(service, context, "r", sword.refs)
    chosen = choose_suggestion(service, context, "r", sword.refs)
    assert chosen.selected_refs == sword.refs
    with pytest.raises(RequestError, match="分歧"):
        resolve_suggestions(service, context, "r", knife.refs)
    assert resolve_suggestions(service, context, "r", sword.refs, item_ids=("i",)) == (sword,)
    reopened = build_persistence_v2_services(
        services.root, id_factory=lambda: uuid4().hex, timestamp_factory=lambda: "now"
    )
    try:
        reloaded = reopened.gui_session_commands.assistant_requests
        reloaded.agent_runtime = service.agent_runtime
        assert read_agent_findings(reloaded, context, "r").selected_refs == sword.refs
        assert choose_suggestion(reloaded, context, "r", knife.refs).selected_refs == knife.refs
        state = reloaded.state(context)
        (request,) = reloaded.requests(state)
        with pytest.raises(RequestError):
            require_choice(request, state, sword)
        require_choice(request, state, knife)
        assert selected_refs(replace(request, revision=2), state) == ()
        assert rows[0].translation == "甲" and not request.effects
        assert "Sword" not in str(state["agent_choices"])
    finally:
        reopened.close()


@pytest.mark.parametrize("damage", ["entry", "disabled", "revoked", "foreign_item", "forged_ref", "missing"])
def test_stale_disabled_foreign_and_unavailable_suggestions_cannot_be_applied(composed, monkeypatch, damage):
    _, service, context = composed
    rows = seed_findings(composed, proposals=("剑", "剑"))
    (single,) = read_agent_findings(service, context, "r").suggestions
    assert len(single.refs) == 2 and len(single.reasons) == 2 and not single.conflict
    refs = single.refs
    items = ("i",)
    if damage == "entry":
        rows[0] = replace(rows[0], translation="手工修改")
        (stale,) = read_agent_findings(service, context, "r").suggestions
        assert stale.stale and stale.translation == "甲" and not stale.execution_eligible
    elif damage == "disabled":
        service.agent_runtime.edits_enabled = False
    elif damage == "revoked":
        service.agent_runtime.authorized = lambda *a: False
        review = read_agent_findings(service, context, "r")
        assert review.gaps and not review.coverage and not review.suggestions
    elif damage == "foreign_item":
        items = ("other",)
    elif damage == "forged_ref":
        refs = [dict(refs[0], index=True)]
    else:

        def missing(*_args):
            raise FileNotFoundError("missing")

        monkeypatch.setattr(service.transcript_store, "read_artifact", missing)
        review = read_agent_findings(service, context, "r")
        assert review.gaps and not review.suggestions
    with pytest.raises(RequestError):
        resolve_suggestions(service, context, "r", refs, item_ids=items)
    assert not service.requests(service.state(context))[0].effects
