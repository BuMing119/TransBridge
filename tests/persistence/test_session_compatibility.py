"""Cross-version Session compatibility against actual pre-delegation code."""

from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from tests.persistence.legacy_session import export_legacy_source, run_legacy_session
from transbridge.application.assistant_requests.agent_delegation import recover_delegation, stage_delegation
from transbridge.application.assistant_requests.archival import compact_request_state, hydrate_request_state
from transbridge.application.assistant_requests.models import (
    Delegation,
    ExecutionDispatch,
    RequestItem,
    RequestStatus,
    UserRequest,
)
from transbridge.application.assistant_requests.transcript import TranscriptManifest
from transbridge.application.contracts import RequestContext
from transbridge.application.sessions import SessionSnapshot
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.persistence.assistant_transcript_store import AssistantTranscriptStore
from transbridge.persistence.v2 import SessionId, SessionRef, SessionRepository
from transbridge.persistence.v2.filesystem import OsPersistenceFilesystem
from transbridge.persistence.v2.models import ReadOnlyWriteRefused, SchemaValidationError
from transbridge.persistence.v2.session_catalog_recovery import recover_catalog_rows
from transbridge.persistence.v2.validated_reads import reuse_validated_reads

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def legacy_source(tmp_path_factory):
    return export_legacy_source(tmp_path_factory.mktemp("old"))


def test_legacy_archive_and_inline_dispatch_round_trip_in_both_versions(tmp_path, legacy_source):
    run_legacy_session(legacy_source, tmp_path, "seed", "s")
    repository = SessionRepository(str(tmp_path), OsPersistenceFilesystem())
    store = AssistantTranscriptStore(str(tmp_path))
    ref = SessionRef(SessionId("s"))
    snapshot = SessionSnapshot.from_dto(repository.load(ref).value)
    archives = snapshot.assistant_data()["request_archives"]
    assert [row["request_id"] for row in archives] == ["archived"]
    hydrated = hydrate_request_state(snapshot.assistant_data(), "s", store)
    assert [row["request_id"] for row in hydrated["requests"]] == ["archived", "open"]
    assert all("delegation" not in row["dispatches"][0] for row in hydrated["requests"])
    state, manifest = compact_request_state(
        hydrated, TranscriptManifest.from_dict(snapshot.transcript_data()), "s", store, keep_recent_terminal=0
    )
    assert state["request_archives"] == archives
    assert "delegation" not in state["requests"][0]["dispatches"][0]
    candidate = replace(snapshot, revision=1, assistant_state=state, transcript_manifest=manifest.to_dict())
    assert repository.save(ref, candidate.to_dto()).value.envelope.schema_version == 5

    run_legacy_session(legacy_source, tmp_path, "continue", "s")
    restored = SessionSnapshot.from_dto(repository.read_snapshot(ref))
    assert restored.revision == 2
    assert restored.backend_messages()[-1]["message_id"] == "legacy-input"
    assert restored.assistant_data()["request_archives"] == archives
    requests = hydrate_request_state(restored.assistant_data(), "s", store)["requests"]
    assert requests[0] == hydrated["requests"][0]
    assert requests[1]["goal"] == "Legacy revision"
    assert requests[1]["revision"] == 2


def test_staged_parent_never_reaches_history_and_legacy_revision_survives_recovery(tmp_path, legacy_source):
    def open_services():
        return build_persistence_v2_services(tmp_path, id_factory=lambda: uuid4().hex, timestamp_factory=lambda: "now")

    services = open_services()
    try:
        commands = services.gui_session_commands
        assert commands.create_and_activate("Test", RequestContext("owner")).is_success
        ref = services.session_lifecycle.active.aggregate.ref
        sid = ref.identity.value
        context = RequestContext("owner", session_id=sid)
        service = commands.assistant_requests
        request = UserRequest("open", sid, "Review", (RequestItem("i", "Inspect"),))
        service.transact(context, lambda state: state.update(requests=[request.to_dict()]))
        service.scheduler.activate(sid, "view")
        turn = service.scheduler.select_next_turn(sid, "view", (request,), allowed_tools=("delegate_agents",))
        task = {"goal": "Check", "item_ids": ["i"], "tools": ["read_entries"]}
        parent = {
            "role": "assistant",
            "content": "",
            "message_id": "parent",
            "control_turn_id": turn.admission.turn_id,
            "tool_calls": [{"id": "call", "name": "delegate_agents", "arguments": {"tasks": [task]}}],
        }
        stage_delegation(service, context, turn.admission, parent)
        initial = {"message_id": "input", "role": "user", "content": "Review"}
        history = [initial, parent]
        service.save_history(context, history, request_id="open")
        assert "parent" not in service.state(context)["recorded_ids"]
        assert commands.save_conversation(ref, history, list(history), context).is_success
        saved = services.session_lifecycle.read_session(ref, context)
        assert saved.backend_messages() == saved.visible_messages() == (initial,)
        manifest = TranscriptManifest.from_dict(saved.transcript_data())
        assert [m.message_id for m in service.transcript_store.read(sid, manifest)] == ["input"]
        assert saved.to_dto().envelope.schema_version == 5
    finally:
        services.close()
    run_legacy_session(legacy_source, tmp_path, "continue", sid)
    services = open_services()
    try:
        service = services.gui_session_commands.assistant_requests
        assert service.state(context)["pending_delegation"]["parent"] == parent
        receipt = recover_delegation(service, context)
        assert receipt["tool_call_id"] == "call" and receipt["is_error"]
        assert recover_delegation(service, context) is None
        restored = services.session_lifecycle.read_session(ref, context)
        assert restored.to_dto().envelope.schema_version == 5
        assert "pending_delegation" not in restored.assistant_data()
        request = service.requests(restored.assistant_data())[0]
        assert request.revision == 2 and request.goal == "Legacy revision" and not request.dispatches
        expected = ["input", "legacy-input", "parent", receipt["message_id"]]
        assert [m["message_id"] for m in restored.backend_messages()] == expected
        manifest = TranscriptManifest.from_dict(restored.transcript_data())
        assert [m.message_id for m in service.transcript_store.read(sid, manifest)] == expected
    finally:
        services.close()


def test_old_version_cannot_mutate_or_quarantine_protected_session(tmp_path, legacy_source):
    run_legacy_session(legacy_source, tmp_path, "seed", "s")
    repository = SessionRepository(str(tmp_path), OsPersistenceFilesystem())
    ref = SessionRef(SessionId("s"))
    path = Path(repository.path_for(ref))
    ordinary = repository.read_snapshot(ref)
    previous = path.read_bytes()
    snapshot = SessionSnapshot.from_dto(ordinary)
    state = snapshot.assistant_data()
    request = UserRequest.from_dict(state["requests"][0])
    execution = replace(request.dispatches[0].execution, dispatch_id="child")
    child = ExecutionDispatch(
        "child", execution, "job", "run", delegation=Delegation("batch", 1, "scope", "Read", ("read_entries",))
    )
    request = replace(request, dispatches=(*request.dispatches, child))
    state["requests"] = [request.to_dict()]
    assert "delegation" not in state["requests"][0]["dispatches"][0]
    state["delegation_format"] = 1
    protected = replace(snapshot, revision=1, assistant_state=state)
    with reuse_validated_reads():
        published = repository.save(ref, protected.to_dto())
        assert published.value.envelope.schema_version == 6
        with pytest.raises(ReadOnlyWriteRefused, match="older schema"):
            repository.save(ref, ordinary)
        with pytest.raises(ReadOnlyWriteRefused, match="older schema"):
            repository.restore_bytes_if_match(
                ref, previous, expected_revision=1, expected_source_hash=published.source_hash
            )
    committed = path.read_bytes()
    run_legacy_session(legacy_source, tmp_path, "protected", "s")
    assert path.read_bytes() == committed
    assert not (tmp_path / "quarantine").exists()
    rows = recover_catalog_rows(str(tmp_path), OsPersistenceFilesystem())
    assert [(row["session_id"], row["name"]) for row in rows] == [("s", "Legacy")]
    assert SessionSnapshot.from_dto(repository.load(ref).value) == protected
    assert repository.read_snapshot(ref) == protected.to_dto()
    finished = replace(
        request, status=RequestStatus.COMPLETED, dispatches=(request.dispatches[0], replace(child, status="succeeded"))
    )
    state["requests"] = [finished.to_dict()]
    store = AssistantTranscriptStore(str(tmp_path))
    state, manifest = compact_request_state(
        state, TranscriptManifest.from_dict(protected.transcript_data()), "s", store, keep_recent_terminal=0
    )
    assert not state["requests"] and len(state["request_archives"]) == 2
    archived = replace(protected, revision=2, assistant_state=state, transcript_manifest=manifest.to_dict())
    assert repository.save(ref, archived.to_dto()).value.envelope.schema_version == 6
    run_legacy_session(legacy_source, tmp_path, "protected", "s")
    reopened = SessionSnapshot.from_dto(repository.read_snapshot(ref))
    hydrated = hydrate_request_state(reopened.assistant_data(), "s", store)
    assert UserRequest.from_dict(hydrated["requests"][1]) == finished
    del state["delegation_format"]
    with pytest.raises(SchemaValidationError):
        repository.save(ref, replace(archived, assistant_state=state).to_dto())
