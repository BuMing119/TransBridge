"""Exercise real Session staging, catalog recovery and transcript publication under deep roots."""

import os

import pytest

from tests.path_fixtures import deep_directory
from transbridge.application.assistant_requests.transcript import TranscriptManifest, TranscriptMessage
from transbridge.filesystem_paths import extended_path
from transbridge.persistence.assistant_transcript_store import AssistantTranscriptStore
from transbridge.persistence.v2 import (
    SESSION_SCHEMA_VERSION,
    OsPersistenceFilesystem,
    PathBoundaryError,
    SchemaEnvelope,
    SessionDto,
    SessionId,
    SessionRef,
    SessionRepository,
)
from transbridge.persistence.v2.session_catalog import SessionCatalogRepository


@pytest.mark.parametrize("minimum_length", [190, 270])
def test_session_save_rebuild_catalog_and_reopen_from_both_path_forms(tmp_path, minimum_length):
    root = deep_directory(tmp_path, minimum_length)
    filesystem = OsPersistenceFilesystem()
    ref = SessionRef(SessionId("identity-1"))
    data = {
        "owner": {"owner_id": "owner", "entrypoint": "gui", "session_id": ref.identity.value},
        "created_at": "now",
        "last_active_at": "now",
        "history": [],
        "assistant_state": {},
        "transcript_manifest": {},
        "name": "长路径会话",
        "messages": [],
        "project_id": None,
        "variant_id": None,
    }
    dto = SessionDto(SchemaEnvelope(SESSION_SCHEMA_VERSION, ref.kind, ref.identity.value, 1, data))
    repository = SessionRepository(str(root), filesystem)
    repository.save(ref, dto)

    assert filesystem.list_files(str(root / "sessions")) == (repository.path_for(ref),)
    rows = SessionCatalogRepository(str(root), filesystem).list()
    assert [row.name for row in rows] == [data["name"]]
    alias = str(extended_path(root, force=True))
    assert SessionCatalogRepository(alias, filesystem).list() == rows
    assert SessionRepository(alias, filesystem).read_snapshot(ref) == dto
    assert not list(extended_path(root / ".staging").iterdir())


@pytest.mark.parametrize("minimum_length", [190, 270])
def test_transcript_segments_reopen_across_long_path_forms(tmp_path, minimum_length):
    root = deep_directory(tmp_path, minimum_length)
    session_id = "identity-1"
    first = TranscriptMessage("input-1", 1, "user", "第一条")
    second = TranscriptMessage("input-2", 2, "user", "第二条")
    store = AssistantTranscriptStore(str(root))
    manifest = store.append(session_id, TranscriptManifest(), (first,))
    alias = AssistantTranscriptStore(str(extended_path(root, force=True)))
    updated = alias.append(session_id, manifest, (second,))

    assert store.read(session_id, updated) == (first, second)
    assert not list(extended_path(root / ".staging").iterdir())


def test_long_session_directory_cannot_redirect_records_outside_root(tmp_path):
    root = deep_directory(tmp_path, 270)
    extended_path(root).mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    link = extended_path(root / "sessions")
    if os.name == "nt":
        import _winapi

        try:
            _winapi.CreateJunction(str(outside), str(link))
        except PermissionError as exc:
            pytest.skip(f"Junction creation is unavailable: {exc}")
    else:
        link.symlink_to(outside, target_is_directory=True)

    repository = SessionRepository(str(root), OsPersistenceFilesystem())
    with pytest.raises(PathBoundaryError):
        repository.path_for(SessionRef(SessionId("identity-1")))
