"""A rejected directive has a bounded explicit exit without replaying accepted work."""

from copy import deepcopy
from dataclasses import replace
import json
from uuid import uuid4

import pytest
import test_request_repository as repository_tests
from test_request_repository import _snapshot

from tests.routing_fixtures import apply_routing_fixture
from transbridge.application.assistant_requests.attachments import attachment_snapshot
from transbridge.application.assistant_requests.model_scope import scoped_history, scoped_state
from transbridge.application.assistant_requests.models import ModelBinding, RequestError
from transbridge.application.assistant_requests.routing import RoutingBatch, apply_proposal
from transbridge.application.assistant_requests.routing_recovery import (
    resolution_kind,
    resolve_routing_input,
    unresolved_directives,
)
from transbridge.application.assistant_requests.skill_context import request_skill_contexts
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.smart_assistant.request_router import routing_messages

composed = repository_tests.composed


def _partial(service, context, *, model_binding=None):
    service.accept_input(
        context,
        "解释术语；翻译所选内容",
        command_id="original",
        model_binding=model_binding,
        selection={"selected_entry_keys": ["original-key"]},
        attachments=[{"name": "guide.txt", "format": "txt", "content": "Use plain language."}],
        skill_context={"name": "plain", "prompt": "Keep the requested terminology."},
    )
    batch = service.prepare_batch(context)
    state = apply_routing_fixture(
        service,
        context,
        batch.batch_id,
        {
            "protocol_version": 1,
            "directives": [
                {
                    "local_id": "done",
                    "message_id": "original",
                    "span": [0, 4],
                    "action": "CREATE",
                    "goal": "explain",
                    "items": [{"item_id": "answer", "description": "explain", "kind": "answer"}],
                },
                {
                    "local_id": "broken",
                    "message_id": "original",
                    "span": [5, 11],
                    "action": "CREATE",
                    "goal": "translate",
                    "items": [],
                },
                {"local_id": "ambiguous", "message_id": "original", "span": [5, 11], "action": "CANCEL"},
            ],
        },
    )
    return batch.batch_id, state


def test_structure_errors_and_legacy_receipts_never_offer_target_selection(composed):
    _, service, context = composed
    _, state = _partial(service, context)
    pending = list(unresolved_directives(state))
    assert [(receipt.local_id, kind) for _, receipt, kind in pending] == [("broken", "replan"), ("ambiguous", "target")]
    batch, receipt, _ = pending[0]
    assert receipt.status == "needs_replan"
    assert resolution_kind(batch, replace(receipt, status="needs_clarification")) == "replan"
    assert (
        resolution_kind(batch, replace(pending[1][1], diagnostic="REQUEST_REVISION_CONFLICT: old target")) == "replan"
    )
    with pytest.raises(RequestError, match="REQUEST_CLARIFICATION_INVALID"):
        service.clarify(context, batch.batch_id, "broken", service.requests(state)[0].request_id, text="这个任务")


def test_replan_preserves_applied_directive_and_references_only_unaccepted_span(composed):
    services, service, context = composed
    identity, before = _partial(service, context)
    old_batch = RoutingBatch.from_dict(before["batches"][0]["batch"])
    after = resolve_routing_input(service, context, identity, "broken", action="replan", command_id="retry")
    assert after["requests"] == before["requests"]
    new_batch = RoutingBatch.from_dict(after["batches"][0]["batch"])
    assert new_batch.proposal == old_batch.proposal and new_batch.proposal_digest == old_batch.proposal_digest
    assert new_batch.receipts[0] == old_batch.receipts[0]
    assert new_batch.receipts[1].status == "replanned"
    assert apply_proposal(service.requests(after), new_batch, new_batch.proposal).batch == new_batch
    retry = after["ingress"][-1]
    assert retry["status"] == "pending" and "解释术语" not in retry["text"] and "翻译所选内容" in retry["text"]
    assert retry["selection"] == before["ingress"][0]["selection"]
    assert retry["context"] == before["ingress"][0]["context"]
    material = attachment_snapshot(service.input_content(context, "retry"))
    assert material["attachments"][0]["content"] == "Use plain language."
    saved = next(m for m in _snapshot(services, context).backend_messages() if m["message_id"] == "retry")
    assert saved["skill_context"] == retry["skill_context"] == before["ingress"][0]["skill_context"]
    assert service.prepare_batch(context).sources[0].message_id == "retry"


def test_repeated_resolution_never_replays_or_creates_duplicate_ingress(composed):
    _, service, context = composed
    identity, _ = _partial(service, context)
    first = resolve_routing_input(service, context, identity, "broken", action="replan", command_id="retry")
    assert resolve_routing_input(service, context, identity, "broken", action="replan", command_id="retry") == first
    with pytest.raises(RequestError, match="REQUEST_CLARIFICATION_INVALID"):
        resolve_routing_input(service, context, identity, "broken", action="replan", command_id="double-click")
    assert service.state(context) == first


def test_discard_is_durable_and_clear_boundary_cannot_be_resurrected(composed):
    _, service, context = composed
    identity, _ = _partial(service, context)
    state = resolve_routing_input(service, context, identity, "broken", action="discard")
    assert [receipt.local_id for _, receipt, _ in unresolved_directives(state)] == ["ambiguous"]
    assert service.prepare_batch(context) is None
    service.transact(context, lambda value: value["batches"][0].update(status="discarded"))
    assert not list(unresolved_directives(service.state(context)))
    with pytest.raises(RequestError, match="REQUEST_CLARIFICATION_INVALID"):
        resolve_routing_input(service, context, identity, "ambiguous", action="replan")


def test_changed_scope_and_write_failure_leave_original_input_recoverable(composed, monkeypatch):
    services, service, context = composed
    identity, before = _partial(service, context)
    with pytest.raises(RequestError):
        resolve_routing_input(service, replace(context, project_id="other"), identity, "broken", action="replan")
    assert service.state(context) == before
    snapshot = deepcopy(_snapshot(services, context).backend_messages())
    monkeypatch.setattr(
        service, "with_transcript", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk full"))
    )
    with pytest.raises(RequestError):
        resolve_routing_input(service, context, identity, "broken", action="replan")
    assert service.state(context) == before
    assert _snapshot(services, context).backend_messages() == snapshot


def test_restart_retains_selected_skills_in_authorized_new_source(composed):
    services, service, context = composed
    _, state = _partial(service, context)
    old = service.requests(state)[0]
    service.command(context, old.request_id, "cancel", old.revision)
    successor = service.restart(context, old.request_id, text="重新处理全部要求", command_id="restart")
    records = _snapshot(services, context).backend_messages()
    assert request_skill_contexts(records, successor) == request_skill_contexts(records, old)
    saved = next(m for m in records if m["message_id"] == "restart")
    assert len(saved["skill_contexts"]) == 1


@pytest.mark.parametrize("prepared_before_restart", [False, True])
def test_aba_inputs_keep_order_and_account_authority_across_restart(composed, prepared_before_restart):
    services, service, context = composed
    a = ModelBinding("first", 1, "快速", "account-a")
    b = ModelBinding("second", 2, "精校", "account-b")
    for index, binding in enumerate((a, b, a)):
        service.accept_input(
            context,
            f"question {index}",
            selection={},
            command_id=f"m{index}",
            model_binding=binding,
            attachments=[{"name": "note.txt", "format": "txt", "content": f"attachment {index}"}],
        )
    before = service.prepare_batch(context) if prepared_before_restart else None
    reopened = build_persistence_v2_services(
        services.root, id_factory=lambda: uuid4().hex, timestamp_factory=lambda: "now"
    )
    try:
        restored = reopened.gui_session_commands.assistant_requests
        restored.ensure_recovered(context)
        for index, binding in enumerate((a, b, a)):
            batch = restored.prepare_batch(context)
            if index == 0 and before:
                assert batch == before
            assert batch.model_binding == binding
            assert [source.message_id for source in batch.sources] == [f"m{index}"]
            state = restored.state(context)
            history = _snapshot(reopened, context).backend_messages()
            payload = routing_messages(batch, restored.requests(state), history=history, state=state)[-1]["content"]
            assert "account-" not in payload and "model_binding" not in payload
            assert f"attachment {index}" in payload
            assert all(f"attachment {other}" not in payload for other in range(3) if other != index)
            data = json.loads(payload)
            expected = ["question 0", "answer 0"] if index == 2 else []
            assert [record["text"].splitlines()[0] for record in data["recent_conversation"]] == expected
            assert [r["goal"] for r in data["requests"]] == expected[:1]
            proposal = repository_tests._proposal(batch)
            proposal["directives"].append({
                "local_id": "reply",
                "message_id": f"m{index}",
                "span": [0, 8],
                "action": "RESPOND",
                "response": f"answer {index}",
            })
            state = apply_routing_fixture(restored, context, batch.batch_id, proposal)
            assert restored.requests(state)[-1].model_binding == binding
        assert restored.prepare_batch(context) is None
        assert [r.model_binding for r in restored.requests(state)] == [a, b, a]
        assert len(_snapshot(reopened, context).backend_messages()) == 6
    finally:
        reopened.close()


def test_replan_restart_and_automatic_turn_reuse_original_binding(composed):
    _, service, context = composed
    binding = ModelBinding("first", 1, "快速", "account-a")
    batch_id, state = _partial(service, context, model_binding=binding)
    request = service.requests(state)[0]
    service.transact(context, lambda s: s.update(selected_model=replace(binding, revision=2).to_dict()))
    resolve_routing_input(service, context, batch_id, "broken", action="replan")
    assert service.prepare_batch(context).model_binding == binding
    service.command(context, request.request_id, "cancel", request.revision)
    successor = service.restart(context, request.request_id, text="重新处理")
    assert successor.model_binding == binding
    service.scheduler.activate(context.session_id, "view")
    selection = service.scheduler.select_next_turn(context.session_id, "view", (successor,))
    assert selection.admission.model_binding == binding


def test_input_identity_and_batch_grouping_include_version_and_permissions(composed):
    _, service, context = composed
    binding = ModelBinding("preset", 1, "快速", "service")
    next_version = replace(binding, revision=2)
    service.accept_input(context, "one", selection={}, command_id="m", model_binding=binding)
    with pytest.raises(RequestError, match="COMMAND_PAYLOAD_CONFLICT"):
        service.accept_input(context, "one", selection={}, command_id="m", model_binding=next_version)
    service.accept_input(context, "two", selection={}, model_binding=next_version)
    authorized = replace(context, permissions=frozenset({"read"}))
    service.accept_input(authorized, "three", selection={}, model_binding=next_version)
    for expected in ("one", "two"):
        batch = service.prepare_batch(context)
        assert [s.text for s in batch.sources] == [expected]
        apply_routing_fixture(service, context, batch.batch_id, repository_tests._proposal(batch))
    with pytest.raises(RequestError, match="REQUEST_SCOPE_MISMATCH"):
        service.prepare_batch(context)
    batch = service.prepare_batch(authorized)
    assert [s.text for s in batch.sources] == ["three"]
    with pytest.raises(RequestError, match="REQUEST_SCOPE_MISMATCH"):
        service.prepare_batch(context)
    assert service.prepare_batch(authorized) == batch


def test_restored_batch_cannot_override_the_accepted_account(composed):
    _, service, context = composed
    binding = ModelBinding("preset", 1, "快速", "service")
    service.accept_input(context, "question", selection={}, model_binding=binding)
    service.prepare_batch(context)
    service.transact(context, lambda state: state["batches"][0]["batch"]["model_binding"].update(account_id="other"))
    with pytest.raises(RequestError, match="REQUEST_SCOPE_MISMATCH"):
        service.prepare_batch(context)
    assert service.state(context)["ingress"][0]["model_binding"] == binding.to_dict()


def test_other_account_cannot_read_answers_summaries_or_attachments(composed):
    services, service, context = composed
    binding = ModelBinding("first", 1, "快速", "account-a")
    other = ModelBinding("other", 2, "精校", "account-b")
    _, state = _partial(service, context, model_binding=binding)
    identity = service.requests(state)[0].request_id
    history = list(_snapshot(services, context).backend_messages())
    history.append({"role": "assistant", "message_id": "answer", "content": "private answer"})
    state["message_owners"] = {"answer": identity}
    state["context_heads"] = {identity: "private summary"}
    assert scoped_history(state, history, other) == []
    assert not scoped_state(state, other)["context_heads"]
    assert scoped_history(state, history, binding) == history
    assert scoped_state(state, binding)["context_heads"] == {identity: "private summary"}
