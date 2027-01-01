from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import multiprocessing
from threading import Barrier
from uuid import uuid4

import pytest

from transbridge.application.assistant_requests.agent_delegation import recover_delegation, stage_delegation
from transbridge.application.assistant_requests.archival import compact_request_state, hydrate_request_state
from transbridge.application.assistant_requests.models import (
    AssistantExecutionRef,
    Delegation,
    ExecutionDispatch,
    RequestItem,
    RequestStatus,
    UserRequest,
)
from transbridge.application.assistant_requests.transcript import TranscriptManifest, TranscriptMessage
from transbridge.application.contracts import DomainError, RequestContext
from transbridge.application.sessions import ControllerSnapshot, SessionSnapshot
from transbridge.application.tasks.models import OwnerRef
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.persistence.assistant_transcript_store import AssistantTranscriptStore
from transbridge.persistence.session_lifecycle import V2SessionSnapshotRepository
from transbridge.persistence.v2 import (
    SESSION_SCHEMA_VERSION,
    QuarantineResult,
    SessionId,
    SessionRef,
    SessionRepository,
)
from transbridge.persistence.v2.filesystem import OsPersistenceFilesystem
from transbridge.persistence.v2.models import (
    AtomicWriteError,
    FutureSchemaResult,
    ReadOnlyWriteRefused,
    SchemaValidationError,
    SessionDto,
    UnsupportedSchemaResult,
)
from transbridge.persistence.v2.schema import serialize_document


def _snapshot() -> SessionSnapshot:
    return SessionSnapshot(
        ref=SessionRef(SessionId("session-a")),
        name="Session A",
        owner=OwnerRef("owner", "gui", session_id="session-a"),
        messages=(),
        backend_history=(),
        backend_summary=None,
        controller=ControllerSnapshot(),
        project_id=None,
        variant_id=None,
        approvals=(),
        jobs=(),
        revision=0,
        created_at="2026-09-12T00:00:00Z",
        last_active_at="2026-09-12T00:00:00Z",
    )


def test_snapshot_request_state_and_manifest_round_trip_without_mutable_aliases(tmp_path) -> None:
    repository = SessionRepository(str(tmp_path), OsPersistenceFilesystem())
    transcript = AssistantTranscriptStore(str(tmp_path))
    manifest = transcript.append("session-a", TranscriptManifest(), (TranscriptMessage("input", 1, "user", "hi"),))
    state = {"requests": [{"request_id": "request-a", "items": ["one"]}]}
    snapshot = replace(_snapshot(), assistant_state=state, transcript_manifest=manifest.to_dict())
    state["requests"][0]["items"].append("other")
    repository.save(snapshot.ref, snapshot.to_dto())
    restored = SessionSnapshot.from_dto(repository.load(snapshot.ref).value)
    assert restored == snapshot
    exported = restored.assistant_data()
    exported["requests"][0]["items"].append("third")
    assert restored.assistant_data()["requests"][0]["items"] == ["one"]
    assert restored.transcript_data() == manifest.to_dict()


def test_two_repository_instances_serialize_revision_check_and_save(tmp_path) -> None:
    repositories = [SessionRepository(str(tmp_path), OsPersistenceFilesystem()) for _ in range(2)]
    original = _snapshot()
    repositories[0].save(original.ref, original.to_dto())
    barrier = Barrier(2)

    def save(index: int):
        adapter = V2SessionSnapshotRepository(repositories[index])
        candidate = replace(original, revision=1, assistant_state={"winner": index})
        barrier.wait(timeout=5)
        try:
            adapter.save(candidate, expected_revision=0, context=RequestContext("owner", session_id="session-a"))
            return index
        except DomainError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(save, range(2)))
    assert outcomes.count("SESSION_REVISION_CONFLICT") == 1
    winner = next(value for value in outcomes if isinstance(value, int))
    current = SessionSnapshot.from_dto(repositories[0].load(original.ref).value)
    assert current.revision == 1
    assert current.assistant_data() == {"winner": winner}


def _hold_lease(root, ready, release) -> None:
    repository = SessionRepository(root, OsPersistenceFilesystem())
    with repository.write_transaction(SessionRef(SessionId("session-a"))):
        ready.set()
        release.wait(15)


def test_other_process_writer_is_refused_then_recovers_after_lease_release(tmp_path) -> None:
    context = multiprocessing.get_context("spawn")
    ready, release = context.Event(), context.Event()
    process = context.Process(target=_hold_lease, args=(str(tmp_path), ready, release))
    process.start()
    try:
        assert ready.wait(10), "child did not acquire its Session lease"
        repository = SessionRepository(str(tmp_path), OsPersistenceFilesystem())
        with pytest.raises(ReadOnlyWriteRefused) as caught:
            repository.save(_snapshot().ref, _snapshot().to_dto())
        assert caught.value.code == "SESSION_WRITER_BUSY"
    finally:
        release.set()
        process.join(10)
        if process.is_alive():
            process.terminate()
            process.join(5)
    assert process.exitcode == 0
    repository.save(_snapshot().ref, _snapshot().to_dto())


def test_damaged_committed_segment_quarantines_manifest_and_refuses_save(tmp_path) -> None:
    repository = SessionRepository(str(tmp_path), OsPersistenceFilesystem())
    store = AssistantTranscriptStore(str(tmp_path))
    manifest = store.append("session-a", TranscriptManifest(), (TranscriptMessage("input", 1, "user", "hi"),))
    snapshot = replace(_snapshot(), transcript_manifest=manifest.to_dict())
    repository.save(snapshot.ref, snapshot.to_dto())
    original = (tmp_path / "sessions" / f"{snapshot.ref.identity.encoded}.json").read_bytes()
    (tmp_path / manifest.segments[0].path).write_bytes(b"broken")
    result = repository.load(snapshot.ref)
    assert isinstance(result, QuarantineResult)
    assert result.reason_code == "SESSION_ATTACHMENTS_INVALID"
    with pytest.raises(SchemaValidationError, match="read-only"):
        repository.save(snapshot.ref, snapshot.to_dto())
    with pytest.raises(ReadOnlyWriteRefused):
        repository.save(snapshot.ref, _snapshot().to_dto())
    with pytest.raises(ReadOnlyWriteRefused):
        repository.delete(snapshot.ref)
    assert (tmp_path / "sessions" / f"{snapshot.ref.identity.encoded}.json").read_bytes() == original


def test_missing_manifest_artifact_keeps_session_read_only(tmp_path) -> None:
    repository = SessionRepository(str(tmp_path), OsPersistenceFilesystem())
    store = AssistantTranscriptStore(str(tmp_path))
    reference = store.write_artifact("session-a", b"full tool result")
    manifest = TranscriptManifest(artifacts=(reference,))
    snapshot = replace(_snapshot(), transcript_manifest=manifest.to_dict())
    repository.save(snapshot.ref, snapshot.to_dto())
    (tmp_path / reference.path).unlink()
    result = repository.load(snapshot.ref)
    assert isinstance(result, QuarantineResult)
    assert result.reason_code == "SESSION_ATTACHMENTS_INVALID"


def test_manifest_publish_failure_keeps_previous_references_and_watermark(tmp_path) -> None:
    class FailingFilesystem(OsPersistenceFilesystem):
        fail = False

        def replace_durable(self, source, destination):
            if self.fail:
                raise OSError("injected durable manifest failure")
            super().replace_durable(source, destination)

    filesystem = FailingFilesystem()
    repository = SessionRepository(str(tmp_path), filesystem)
    original = _snapshot()
    repository.save(original.ref, original.to_dto())
    store = AssistantTranscriptStore(str(tmp_path))
    manifest = store.append("session-a", TranscriptManifest(), (TranscriptMessage("input", 1, "user", "hi"),))
    candidate = replace(
        original,
        revision=1,
        assistant_state={"agent_messages": {"run": []}},
        transcript_manifest=replace(manifest, input_watermark=1).to_dict(),
    )
    assert candidate.to_dto().envelope.schema_version == SESSION_SCHEMA_VERSION
    filesystem.fail = True
    with pytest.raises(AtomicWriteError):
        repository.save(candidate.ref, candidate.to_dto())
    persisted = repository.load(original.ref).value
    assert persisted.envelope.schema_version == SESSION_SCHEMA_VERSION
    restored = SessionSnapshot.from_dto(persisted)
    assert restored == original
    assert (tmp_path / manifest.segments[0].path).exists()


@pytest.mark.parametrize("version", [1, 2, 3, 4, 5, 6, SESSION_SCHEMA_VERSION + 1])
def test_unsupported_session_version_remains_read_only_and_discoverable(tmp_path, version):
    repository = SessionRepository(str(tmp_path), OsPersistenceFilesystem())
    snapshot = _snapshot()
    document = snapshot.to_dto().envelope.to_dict()
    document["schema_version"] = version
    raw = serialize_document(document)
    path = tmp_path / "sessions" / f"{snapshot.ref.identity.encoded}.json"
    path.parent.mkdir()
    path.write_bytes(raw)
    outcome = FutureSchemaResult if version > SESSION_SCHEMA_VERSION else UnsupportedSchemaResult
    assert repository.load(snapshot.ref) == outcome(snapshot.ref, version, SESSION_SCHEMA_VERSION)
    with pytest.raises(SchemaValidationError):
        repository.save(snapshot.ref, SessionDto(replace(snapshot.to_dto().envelope, schema_version=version)))
    with pytest.raises(SchemaValidationError):
        repository.read_snapshot(snapshot.ref)
    with pytest.raises(ReadOnlyWriteRefused):
        repository.save(snapshot.ref, snapshot.to_dto())
    with pytest.raises(ReadOnlyWriteRefused):
        repository.delete(snapshot.ref)
    assert path.read_bytes() == raw
    assert not (tmp_path / "quarantine").exists()
    assert not (tmp_path / "backups").exists()


def test_staged_parent_never_reaches_history_and_restart_records_one_rejection(tmp_path):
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
        assert saved.to_dto().envelope.schema_version == SESSION_SCHEMA_VERSION
    finally:
        services.close()
    services = open_services()
    try:
        service = services.gui_session_commands.assistant_requests
        assert service.state(context)["pending_delegation"]["parent"] == parent
        receipt = recover_delegation(service, context)
        assert receipt["tool_call_id"] == "call" and receipt["is_error"]
        assert recover_delegation(service, context) is None
        restored = services.session_lifecycle.read_session(ref, context)
        assert restored.to_dto().envelope.schema_version == SESSION_SCHEMA_VERSION
        assert "pending_delegation" not in restored.assistant_data()
        request = service.requests(restored.assistant_data())[0]
        assert request.revision == 1 and request.goal == "Review" and not request.dispatches
        expected = ["input", "parent", receipt["message_id"]]
        assert [m["message_id"] for m in restored.backend_messages()] == expected
        manifest = TranscriptManifest.from_dict(restored.transcript_data())
        assert [m.message_id for m in service.transcript_store.read(sid, manifest)] == expected
    finally:
        services.close()


def test_ordinary_and_delegated_dispatches_share_one_format_through_archiving(tmp_path):
    snapshot = _snapshot()
    ref = snapshot.ref
    sid = ref.identity.value
    repository = SessionRepository(str(tmp_path), OsPersistenceFilesystem())
    store = AssistantTranscriptStore(str(tmp_path))
    execution = AssistantExecutionRef("r", 1, ("i",), "a", "ordinary", "turn", sid)
    ordinary = ExecutionDispatch("ordinary", execution, "job", "run", "succeeded")
    request = UserRequest("r", sid, "Review", (RequestItem("i", "Inspect"),), dispatches=(ordinary,))
    initial = replace(snapshot, assistant_state={"requests": [request.to_dict()]})
    assert repository.save(ref, initial.to_dto()).value.envelope.schema_version == SESSION_SCHEMA_VERSION
    child = ExecutionDispatch(
        "child",
        replace(execution, dispatch_id="child"),
        "other-job",
        "child-run",
        delegation=Delegation("batch", 1, "scope", "Read", ("read_entries",)),
    )
    active = replace(request, dispatches=(ordinary, child))
    running = replace(initial, revision=1, assistant_state={"requests": [active.to_dict()]})
    assert repository.save(ref, running.to_dto()).value.envelope.schema_version == SESSION_SCHEMA_VERSION
    reopened = SessionSnapshot.from_dto(repository.load(ref).value)
    assert reopened == running
    finished = replace(
        active, status=RequestStatus.COMPLETED, dispatches=(ordinary, replace(child, status="succeeded"))
    )
    state, manifest = compact_request_state(
        {"requests": [finished.to_dict()]}, TranscriptManifest(), sid, store, keep_recent_terminal=0
    )
    assert not state["requests"] and len(state["request_archives"]) == 1
    archived = replace(running, revision=2, assistant_state=state, transcript_manifest=manifest.to_dict())
    assert repository.save(ref, archived.to_dto()).value.envelope.schema_version == SESSION_SCHEMA_VERSION
    reopened = SessionSnapshot.from_dto(repository.read_snapshot(ref))
    hydrated = hydrate_request_state(reopened.assistant_data(), sid, store)
    assert UserRequest.from_dict(hydrated["requests"][0]) == finished
    with pytest.raises(SchemaValidationError):
        repository.save(ref, replace(archived, transcript_manifest={}).to_dto())
    assert SessionSnapshot.from_dto(repository.read_snapshot(ref)) == archived


def test_restore_refuses_unavailable_attachments_before_publishing(tmp_path):
    store = AssistantTranscriptStore(str(tmp_path))
    repository = SessionRepository(str(tmp_path), OsPersistenceFilesystem())
    snapshot = _snapshot()
    artifact = store.write_artifact("session-a", b"unavailable")
    old = replace(snapshot, transcript_manifest=TranscriptManifest(artifacts=(artifact,)).to_dict())
    current = repository.save(snapshot.ref, snapshot.to_dto())
    (tmp_path / artifact.path).unlink()
    with pytest.raises(SchemaValidationError, match="read-only"):
        repository.restore_bytes_if_match(
            snapshot.ref,
            serialize_document(old.to_dto().envelope.to_dict()),
            expected_revision=snapshot.revision,
            expected_source_hash=current.source_hash,
        )
    assert repository.read_snapshot(snapshot.ref) == snapshot.to_dto()


def test_obsolete_archive_index_cannot_be_loaded_replaced_or_deleted(tmp_path):
    snapshot = _snapshot()
    repository = SessionRepository(str(tmp_path), OsPersistenceFilesystem())
    path = tmp_path / "sessions" / f"{snapshot.ref.identity.encoded}.json"
    path.parent.mkdir()
    raw = serialize_document(
        replace(snapshot, assistant_state={"request_archives": [{"version": 1}]}).to_dto().envelope.to_dict()
    )
    path.write_bytes(raw)
    with pytest.raises(SchemaValidationError):
        repository.read_snapshot(snapshot.ref)
    with pytest.raises(ReadOnlyWriteRefused):
        repository.save(snapshot.ref, snapshot.to_dto())
    with pytest.raises(ReadOnlyWriteRefused):
        repository.delete(snapshot.ref)
    assert path.read_bytes() == raw
