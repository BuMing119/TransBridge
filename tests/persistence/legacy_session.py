"""Exercise the pre-delegation reader and writer in a separate interpreter."""

from dataclasses import replace
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

LEGACY_COMMIT = "414c111cebce1d854f8f01ff1c2993603b7ac7e0"


def export_legacy_source(path: Path) -> Path:
    archive = subprocess.check_output(
        ["git", "archive", "--format=zip", LEGACY_COMMIT, "src"], cwd=Path(__file__).resolve().parents[2]
    )
    with ZipFile(BytesIO(archive)) as files:
        files.extractall(path)
    return (path / "src").resolve()


def run_legacy_session(source: Path, root: Path, action: str, session_id: str) -> None:
    subprocess.run(
        [sys.executable, "-I", "-B", __file__, str(source), str(root.resolve()), action, session_id],
        check=True,
        timeout=60,
    )


def _seed(ref, store):
    from transbridge.application.assistant_requests.archival import compact_request_state
    from transbridge.application.assistant_requests.models import (
        AssistantExecutionRef,
        ExecutionDispatch,
        RequestItem,
        RequestStatus,
        UserRequest,
    )
    from transbridge.application.assistant_requests.transcript import TranscriptManifest
    from transbridge.application.sessions import ControllerSnapshot, SessionSnapshot
    from transbridge.application.tasks.models import OwnerRef

    session_id = ref.identity.value
    requests = []
    for identity, status in (("archived", RequestStatus.COMPLETED), ("open", RequestStatus.OPEN)):
        execution = AssistantExecutionRef(identity, 1, ("i",), "attempt", identity, "turn", session_id)
        request = UserRequest(
            identity,
            session_id,
            f"Goal {identity}",
            (RequestItem("i", "Inspect"),),
            status=status,
            dispatches=(ExecutionDispatch(identity, execution, f"job-{identity}", f"run-{identity}", "succeeded"),),
        )
        requests.append(request.to_dict())
    state, manifest = compact_request_state(
        {"requests": requests}, TranscriptManifest(), session_id, store, keep_recent_terminal=0
    )
    return SessionSnapshot(
        ref=ref,
        name="Legacy",
        owner=OwnerRef("owner", "gui", session_id=session_id),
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
        assistant_state=state,
        transcript_manifest=manifest.to_dict(),
    )


def _continue(snapshot, store):
    from transbridge.application.assistant_requests.archival import compact_request_state, hydrate_request_state
    from transbridge.application.assistant_requests.history import stage_transcript
    from transbridge.application.assistant_requests.models import UserRequest
    from transbridge.application.assistant_requests.transcript import TranscriptManifest

    session_id = snapshot.ref.identity.value
    state = hydrate_request_state(snapshot.assistant_data(), session_id, store)
    requests = [UserRequest.from_dict(row) for row in state["requests"]]
    index = next(i for i, request in enumerate(requests) if not request.terminal)
    requests[index] = replace(requests[index], goal="Legacy revision", revision=requests[index].revision + 1)
    state["requests"] = [request.to_dict() for request in requests]
    state, manifest = compact_request_state(
        state, TranscriptManifest.from_dict(snapshot.transcript_data()), session_id, store, keep_recent_terminal=0
    )
    snapshot = replace(
        snapshot, revision=snapshot.revision + 1, assistant_state=state, transcript_manifest=manifest.to_dict()
    )
    records = [*snapshot.backend_messages(), {"message_id": "legacy-input", "role": "user", "content": "Follow-up"}]
    return stage_transcript(snapshot, records, store, visible_messages=records)


def _check_protected(repository, ref):
    import pytest

    from transbridge.persistence.v2 import (
        FutureSchemaResult,
        ReadOnlyWriteRefused,
        SchemaEnvelope,
        SchemaValidationError,
        SessionDto,
    )
    from transbridge.persistence.v2.filesystem import OsPersistenceFilesystem
    from transbridge.persistence.v2.session_catalog_recovery import recover_catalog_rows

    result = repository.load(ref)
    assert isinstance(result, FutureSchemaResult)
    assert result.read_only and result.found_version == 6 and result.supported_version == 5
    with pytest.raises(SchemaValidationError):
        repository.read_snapshot(ref)
    data = {"name": "Older", "messages": [], "project_id": None, "variant_id": None}
    old = SessionDto(SchemaEnvelope(5, ref.kind, ref.identity.value, 1, data))
    with pytest.raises(ReadOnlyWriteRefused) as refused:
        repository.save(ref, old)
    assert refused.value.code == "FUTURE_SCHEMA_READ_ONLY"
    with pytest.raises(ReadOnlyWriteRefused) as refused:
        repository.delete(ref)
    assert refused.value.code == "FUTURE_SCHEMA_READ_ONLY"
    rows = recover_catalog_rows(repository.root, OsPersistenceFilesystem())
    assert next(row for row in rows if row["session_id"] == ref.identity.value)["recovery"] == "degraded"


def _run(source, root, action, session_id):
    sys.path.insert(0, source)
    import transbridge
    from transbridge.application.sessions import SessionSnapshot
    from transbridge.persistence.assistant_transcript_store import AssistantTranscriptStore
    from transbridge.persistence.v2 import SessionId, SessionRef, SessionRepository
    from transbridge.persistence.v2.filesystem import OsPersistenceFilesystem

    assert Path(transbridge.__file__).resolve().is_relative_to(source)
    repository = SessionRepository(root, OsPersistenceFilesystem())
    store = AssistantTranscriptStore(root)
    ref = SessionRef(SessionId(session_id))
    if action == "seed":
        snapshot = _seed(ref, store)
    elif action == "continue":
        snapshot = _continue(SessionSnapshot.from_dto(repository.load(ref).value), store)
    elif action == "protected":
        _check_protected(repository, ref)
        return
    else:
        raise ValueError(action)
    repository.save(ref, snapshot.to_dto())


if __name__ == "__main__":
    _run(*sys.argv[1:])
