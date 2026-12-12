"""Contention and reentrancy of the OS lease used during project publication."""

from concurrent.futures import ThreadPoolExecutor
import os

import pytest

from transbridge.filesystem_paths import extended_path
from transbridge.persistence.v2 import OsPersistenceFilesystem, ReadOnlyWriteRefused
from transbridge.persistence.v2.session_write_lease import persistence_write_lease


def _catalog_lease(root):
    return persistence_write_lease(str(root), "catalog", OsPersistenceFilesystem(), "PROJECT_CATALOG_WRITER_BUSY")


@pytest.mark.parametrize("contents", [b"", b"0"])
def test_nested_leases_hold_the_same_lock_until_outer_release(tmp_path, contents):
    lock = tmp_path / ".leases" / "catalog.lock"
    lock.parent.mkdir()
    lock.write_bytes(contents)
    alias = extended_path(tmp_path, force=True)

    def competing_writer():
        with _catalog_lease(alias):
            return "acquired"

    with ThreadPoolExecutor(max_workers=1) as pool:
        with _catalog_lease(tmp_path):
            with _catalog_lease(alias):
                pass
            with pytest.raises(ReadOnlyWriteRefused) as exc:
                pool.submit(competing_writer).result(timeout=5)
            assert exc.value.code == "PROJECT_CATALOG_WRITER_BUSY"
        assert pool.submit(competing_writer).result(timeout=5) == "acquired"
    assert lock.read_bytes() == contents


@pytest.mark.skipif(os.name != "nt", reason="Windows mandatory byte-range locks")
def test_contending_for_locked_empty_file_reports_busy_without_writing(tmp_path):
    import msvcrt

    lock = tmp_path / ".leases" / "catalog.lock"
    lock.parent.mkdir()
    with lock.open("xb") as first:
        msvcrt.locking(first.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            with pytest.raises(ReadOnlyWriteRefused) as exc, _catalog_lease(tmp_path):
                pytest.fail("A competing writer obtained the same byte-range lock")
            assert exc.value.code == "PROJECT_CATALOG_WRITER_BUSY"
        finally:
            msvcrt.locking(first.fileno(), msvcrt.LK_UNLCK, 1)
    assert lock.read_bytes() == b""


def test_lease_file_open_failure_is_not_reported_as_contention(tmp_path):
    (tmp_path / ".leases" / "catalog.lock").mkdir(parents=True)
    with pytest.raises((IsADirectoryError, PermissionError)), _catalog_lease(tmp_path):
        pytest.fail("A directory cannot be opened as a lease file")


def test_unrelated_os_error_during_lock_is_preserved(tmp_path, monkeypatch):
    denied = PermissionError(13, "Access denied")

    def deny_lock(fd, *, acquire):
        raise denied

    monkeypatch.setattr("transbridge.persistence.v2.session_write_lease._set_lock", deny_lock)
    with pytest.raises(PermissionError) as exc, _catalog_lease(tmp_path):
        pytest.fail("A failed lock did not prevent entry")
    assert exc.value is denied
