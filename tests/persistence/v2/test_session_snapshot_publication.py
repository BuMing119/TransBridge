"""Detached Session reads can overlap an independent repository's writes."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import os
from pathlib import Path
from threading import Event, RLock

import pytest

from transbridge.persistence.v2 import (
    AtomicWriteError,
    OsPersistenceFilesystem,
    SessionDto,
    SessionId,
    SessionRef,
    SessionRepository,
    filesystem,
)

from .test_repository import _session_dto

REF = SessionRef(SessionId("session-1"))


@pytest.mark.skipif(os.name != "nt", reason="Windows forbids replacing an open destination")
@pytest.mark.parametrize("operation", ["save", "delete"])
def test_detached_session_reader_finishes_old_record_before_publication(tmp_path, monkeypatch, operation):
    reader_fs = OsPersistenceFilesystem()
    reader = SessionRepository(str(tmp_path), reader_fs)
    writer = SessionRepository(str(tmp_path), OsPersistenceFilesystem())
    before = _session_dto()
    after = SessionDto(replace(before.envelope, revision=2, data={**before.envelope.data, "name": "Updated"}))
    writer.save(REF, before)
    opened, contended = Event(), Event()

    class ObservedLock:
        def __init__(self):
            self.lock = RLock()

        def __enter__(self):
            if not self.lock.acquire(blocking=False):
                contended.set()
                self.lock.acquire()

        def __exit__(self, *_):
            self.lock.release()

    def hold_reader(path):
        with Path(path).open("rb") as stream:
            opened.set()
            assert contended.wait(5)
            return stream.read()

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as pool:
        patch.setattr(filesystem, "RLock", ObservedLock)
        patch.setattr(reader_fs, "read_bytes", hold_reader)
        reading = pool.submit(reader.read_snapshot, REF)
        assert opened.wait(5)
        if operation == "save":
            assert writer.save(REF, after).value == after
        else:
            writer.delete(REF)
        assert reading.result(timeout=5) == before
    if operation == "save":
        assert reader.read_snapshot(REF) == after
    else:
        with pytest.raises(FileNotFoundError):
            reader.read_snapshot(REF)


def test_session_snapshot_does_not_wait_for_root_write_transaction(tmp_path):
    writer = SessionRepository(str(tmp_path), OsPersistenceFilesystem())
    reader = SessionRepository(str(tmp_path), OsPersistenceFilesystem())
    original = _session_dto()
    writer.save(REF, original)
    with ThreadPoolExecutor(max_workers=1) as pool, writer.write_transaction(REF):
        assert pool.submit(reader.read_snapshot, REF).result(timeout=5) == original


@pytest.mark.skipif(os.name != "nt", reason="Windows forbids replacing an open destination")
def test_session_save_retries_only_the_verified_move_after_reader_closes(tmp_path, monkeypatch):
    fs = OsPersistenceFilesystem()
    repository = SessionRepository(str(tmp_path), fs)
    before = _session_dto()
    after = SessionDto(replace(before.envelope, revision=2))
    repository.save(REF, before)
    move = fs.replace_durable
    moves = []
    with Path(repository.path_for(REF)).open("rb") as reader:

        def move_with_reader(source, destination):
            moves.append((source, destination))
            try:
                move(source, destination)
            finally:
                reader.close()

        monkeypatch.setattr(fs, "replace_durable", move_with_reader)
        assert repository.save(REF, after).value == after
    assert len(moves) == 2 and moves[0] == moves[1]
    assert not Path(moves[0][0]).exists()
    assert repository.read_snapshot(REF) == after


@pytest.mark.parametrize(("code", "attempts"), [(5, 4), (32, 4), (19, 1)])
def test_session_move_denial_is_bounded_and_preserves_cause(tmp_path, monkeypatch, code, attempts):
    fs = OsPersistenceFilesystem()
    repository = SessionRepository(str(tmp_path), fs)
    before = _session_dto()
    repository.save(REF, before)
    failures = []

    def deny(source, destination):
        error = PermissionError("cannot replace")
        error.winerror = code
        failures.append(error)
        raise error

    monkeypatch.setattr(fs, "replace_durable", deny)
    with pytest.raises(AtomicWriteError) as error:
        repository.save(REF, SessionDto(replace(before.envelope, revision=2)))
    assert len(failures) == (attempts if os.name == "nt" else 1)
    assert error.value.__cause__ is failures[-1]
    assert repository.read_snapshot(REF) == before


@pytest.mark.skipif(os.name != "nt", reason="Windows forbids replacing an open destination")
def test_external_open_handle_still_reports_session_publication_failure(tmp_path):
    repository = SessionRepository(str(tmp_path), OsPersistenceFilesystem())
    before = _session_dto()
    repository.save(REF, before)
    with Path(repository.path_for(REF)).open("rb"), pytest.raises(AtomicWriteError) as error:
        repository.save(REF, SessionDto(replace(before.envelope, revision=2)))
    assert isinstance(error.value.__cause__, PermissionError)
    assert repository.read_snapshot(REF) == before
