# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Process-scoped OS leases for Session compare-and-save transactions."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import hashlib
import os
from threading import local

from transbridge.filesystem_paths import native_path

from .filesystem import OsPersistenceFilesystem, PersistenceFilesystemPort, RepositoryPaths, canonical_path_key
from .models import ReadOnlyWriteRefused

_HELD = local()
_ERROR_LOCK_VIOLATION = 33


if os.name == "nt":
    import ctypes
    from ctypes import wintypes
    import msvcrt

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    for _operation in (_kernel.LockFile, _kernel.UnlockFile):
        _operation.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD)
        _operation.restype = wintypes.BOOL
else:
    import fcntl


def _set_lock(fd: int, *, acquire: bool) -> None:
    if os.name == "nt":
        # The CRT maps both ERROR_LOCK_VIOLATION and access denied to EACCES.
        # Use the same nonblocking byte range but keep the Win32 error code.
        operation = _kernel.LockFile if acquire else _kernel.UnlockFile
        if not operation(msvcrt.get_osfhandle(fd), 0, 0, 1, 0):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB if acquire else fcntl.LOCK_UN)


@contextmanager
def session_write_lease(root: str, session_id: str, filesystem: PersistenceFilesystemPort) -> Iterator[None]:
    with persistence_write_lease(
        root, f"session-{hashlib.sha256(session_id.encode()).hexdigest()}", filesystem, "SESSION_WRITER_BUSY"
    ):
        yield


@contextmanager
def persistence_write_lease(
    root: str, identity: str, filesystem: PersistenceFilesystemPort, busy_code: str
) -> Iterator[None]:
    """Fail fast when another process owns this Session's write boundary.

    OS locks are released on process death. The persistent lock file is only an
    identity, never evidence that a dead process still owns a lease. Injected
    in-memory adapters share the repository root lock without touching real disk.
    """
    if not isinstance(filesystem, OsPersistenceFilesystem):
        yield
        return
    paths = RepositoryPaths(root, filesystem)
    path = str(native_path(paths.guard(os.path.join(paths.root, ".leases", f"{identity}.lock"))))
    lease_key = canonical_path_key(path)
    held = getattr(_HELD, "paths", None)
    if held is None:
        held = _HELD.paths = set()
    if lease_key in held:
        yield
        return
    filesystem.make_dirs(os.path.dirname(path))
    # Keep one persistent file. Windows can lock a byte beyond EOF, so even
    # first-time contenders need no initialization write into a locked range.
    with open(path, "a+b") as stream:
        try:
            _set_lock(stream.fileno(), acquire=True)
        except OSError as exc:
            busy = (
                getattr(exc, "winerror", None) == _ERROR_LOCK_VIOLATION
                if os.name == "nt"
                else isinstance(exc, BlockingIOError)
            )
            if not busy:
                raise
            raise ReadOnlyWriteRefused(
                busy_code, "Another process owns this persistence write boundary; reload and retry after it releases."
            ) from exc
        held.add(lease_key)
        try:
            yield
        finally:
            held.remove(lease_key)
            _set_lock(stream.fileno(), acquire=False)
