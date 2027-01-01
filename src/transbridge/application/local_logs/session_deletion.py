# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Durable, content-free refusal of late assistant writes after confirmed deletion."""

from pathlib import Path
from threading import Lock

from transbridge.filesystem_paths import extended_path

from . import runtime
from .paths import assistant_directory
from .protection import check_directory, plain_file

_NAME = ".transbridge-deleted"
_MARK = b"transbridge.local.v1:deleted"
_pending: set[tuple[Path, str, str]] = set()
_lock = Lock()
_marker_writer = Lock()


def is_deleted(root: Path, owner: str, session_id: str) -> bool:
    root = extended_path(root, force=True)
    with _lock:
        if (root, owner, session_id) in _pending:
            return True
    directory = assistant_directory(root, owner, session_id)
    path = directory / _NAME
    try:
        check_directory(root, directory)
        if plain_file(path).st_size == len(_MARK) and path.read_bytes() == _MARK:
            return True
    except FileNotFoundError:
        return False
    raise OSError("Unrecognized session log deletion marker")


def _persist(root: Path, owner: str, session_id: str) -> bool:
    # Startup cleanup can observe a deletion while its foreground call is
    # creating the marker. Never inspect a partially written marker here.
    with _marker_writer:
        return _write_marker(root, owner, session_id)


def _write_marker(root: Path, owner: str, session_id: str) -> bool:
    try:
        directory = assistant_directory(root, owner, session_id)
        check_directory(root, directory, create=True)
        path = directory / _NAME
        try:
            with path.open("xb") as file:
                file.write(_MARK)
        except FileExistsError:
            if plain_file(path).st_size != len(_MARK) or path.read_bytes() != _MARK:
                raise OSError("Session log deletion marker unavailable") from None
    except (OSError, ValueError):
        runtime.report_missing()
        return False
    with _lock:
        _pending.discard((root, owner, session_id))
    return True


def retry_markers(root: Path) -> None:
    with _lock:
        pending = [key for key in _pending if key[0] == root]
    for key in pending:
        _persist(*key)


def delete_session_logs(owner: str, session_id: str) -> bool:
    """Commit a small tombstone before returning. All directory scans are deferred."""
    root = runtime.log_root()
    if root is None:
        return True
    traversal_root = extended_path(root, force=True)
    with _lock:
        _pending.add((traversal_root, owner, session_id))
    durable = _persist(traversal_root, owner, session_id)
    runtime.request_cleanup(root)
    return durable
