# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Injectable filesystem boundary and root-confined path derivation."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import ctypes
import hashlib
import os
from pathlib import Path
from threading import Lock, RLock
from time import sleep
from typing import Protocol, runtime_checkable
from weakref import WeakValueDictionary

from transbridge.filesystem_paths import extended_path

from .ids import EntityKind, EntityRef, ProjectRef
from .models import AtomicWriteError, BackupVerificationError, PathBoundaryError

_session_io_locks: WeakValueDictionary[str, RLock] = WeakValueDictionary()
_session_io_guard = Lock()


@runtime_checkable
class PersistenceFilesystemPort(Protocol):
    """All persistence disk effects cross this fault-injectable boundary."""

    def canonicalize(self, path: str) -> str: ...

    def exists(self, path: str) -> bool: ...

    def read_bytes(self, path: str) -> bytes: ...

    def list_files(self, directory: str) -> tuple[str, ...]: ...

    def list_tree_files(self, directory: str) -> tuple[str, ...]: ...

    def make_dirs(self, path: str) -> None: ...

    def write_bytes(self, path: str, data: bytes) -> None: ...

    def replace(self, source: str, destination: str) -> None: ...

    def replace_durable(self, source: str, destination: str) -> None: ...

    def remove(self, path: str, *, missing_ok: bool = False) -> None: ...

    def remove_empty_tree(self, directory: str) -> None: ...


FilesystemPort = PersistenceFilesystemPort


def canonical_path_key(path: str) -> str:
    """Compare resolved paths without changing the filename used for I/O."""
    # Windows realpath can retain the extended prefix when a file appears
    # during resolution. Compare both drive and UNC paths in extended form.
    if os.name == "nt" and not path.startswith("\\\\.\\"):
        path = str(extended_path(path, force=True))
    return os.path.normcase(path)


@contextmanager
def session_record_io(ref: EntityRef, path: str) -> Iterator[None]:
    """Keep Windows snapshot handles closed during replacement of the same record."""
    if os.name != "nt" or ref.kind is not EntityKind.SESSION:
        yield
        return
    # Catalog recovery can read snapshots while holding its own lock. Never
    # take the root write lease here or hold this lock across validation.
    key = canonical_path_key(path)
    with _session_io_guard:
        lock = _session_io_locks.setdefault(key, RLock())
    with lock:
        yield


def _within_root(root: str, canonical: str) -> bool:
    root_key = canonical_path_key(root)
    return os.path.commonpath((root_key, canonical_path_key(canonical))) == root_key


def _fsync_directory(path: str) -> None:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    descriptor = os.open(path, flags)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class OsPersistenceFilesystem:
    """Local adapter. Repository tests use injected fakes, never real project data."""

    def canonicalize(self, path: str) -> str:
        absolute = os.path.abspath(path)
        native = str(extended_path(absolute))
        canonical = os.path.realpath(native)
        # Resolve junctions even beyond MAX_PATH, but do not mix path forms
        # when only a child of an ordinary root needed the extended prefix.
        if os.name == "nt" and native != absolute:
            if canonical.startswith("\\\\?\\UNC\\"):
                return "\\\\" + canonical[8:]
            if canonical.startswith("\\\\?\\") and canonical[5:7] == ":\\":
                return canonical[4:]
        return canonical

    def exists(self, path: str) -> bool:
        return extended_path(path).exists()

    def read_bytes(self, path: str) -> bytes:
        return extended_path(path).read_bytes()

    def list_files(self, directory: str) -> tuple[str, ...]:
        try:
            entries = extended_path(directory, force=True).iterdir()
            files = (self.canonicalize(os.path.join(directory, entry.name)) for entry in entries if entry.is_file())
            return tuple(sorted(files, key=os.path.normcase))
        except FileNotFoundError:
            return ()

    def list_tree_files(self, directory: str) -> tuple[str, ...]:
        root = Path(directory)
        if not root.exists():
            return ()
        canonical_root = self.canonicalize(str(root))
        files: list[str] = []
        for current_root, directory_names, file_names in os.walk(root, followlinks=False):
            canonical_current = self.canonicalize(current_root)
            try:
                within_root = _within_root(canonical_root, canonical_current)
            except ValueError as exc:
                raise OSError("Project-owned directory escaped its authorized root") from exc
            if not within_root:
                raise OSError("Project-owned directory escaped its authorized root")
            for name in tuple(directory_names):
                path = os.path.join(current_root, name)
                if os.path.islink(path):
                    raise OSError("Project-owned directory contains a symbolic link")
            for name in file_names:
                path = os.path.join(current_root, name)
                if os.path.islink(path):
                    raise OSError("Project-owned directory contains a symbolic link")
                files.append(self.canonicalize(path))
        return tuple(sorted(files, key=os.path.normcase))

    def make_dirs(self, path: str) -> None:
        extended_path(path).mkdir(parents=True, exist_ok=True)

    def write_bytes(self, path: str, data: bytes) -> None:
        with extended_path(path).open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())

    def replace(self, source: str, destination: str) -> None:
        os.replace(extended_path(source), extended_path(destination))

    def replace_durable(self, source: str, destination: str) -> None:
        """Replace a recovery boundary and flush its directory entry."""

        if os.name == "nt":
            move_file = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
            move_file.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32)
            move_file.restype = ctypes.c_int
            movefile_replace_existing = 0x00000001
            movefile_write_through = 0x00000008
            if not move_file(
                str(extended_path(source)),
                str(extended_path(destination)),
                movefile_replace_existing | movefile_write_through,
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            return

        os.replace(source, destination)
        source_parent = os.path.dirname(source)
        destination_parent = os.path.dirname(destination)
        _fsync_directory(destination_parent)
        if os.path.normcase(source_parent) != os.path.normcase(destination_parent):
            _fsync_directory(source_parent)

    def remove(self, path: str, *, missing_ok: bool = False) -> None:
        extended_path(path).unlink(missing_ok=missing_ok)

    def remove_empty_tree(self, directory: str) -> None:
        root = Path(directory)
        if not root.exists():
            return
        for current_root, _directory_names, _file_names in os.walk(root, topdown=False, followlinks=False):
            Path(current_root).rmdir()


class RepositoryPaths:
    def __init__(self, root: str, filesystem: PersistenceFilesystemPort) -> None:
        if not os.path.isabs(root):
            raise PathBoundaryError("persistence root must be absolute")
        self._filesystem = filesystem
        self.root = filesystem.canonicalize(root)

    def record(self, ref: EntityRef) -> str:
        return self._path(*_scope(ref), f"{ref.identity.encoded}.json")

    def backup(self, ref: EntityRef, digest: str, version: int) -> str:
        return self._path("backups", *_scope(ref), ref.identity.encoded, f"{digest}.v{version}.json")

    def quarantine_payload(self, ref: EntityRef, digest: str) -> str:
        return self._path("quarantine", *_scope(ref), f"{ref.identity.encoded}-{digest}.json")

    def quarantine_report(self, ref: EntityRef, digest: str) -> str:
        return self._path("quarantine", *_scope(ref), f"{ref.identity.encoded}-{digest}.report.json")

    def staging(self, ref: EntityRef, token: str, purpose: str) -> str:
        # Staging is internal: keep UUID identities and tokens out of nested filenames
        # so ordinary Windows data roots do not exceed MAX_PATH during a save.
        identity = "\0".join((*_scope(ref), ref.identity.value, purpose, token))
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        return self._path(".staging", f"{digest}.tmp")

    def project_terminology(self, ref: ProjectRef) -> str:
        """Locate Project-owned terminology assets without exposing root joins to UI code."""

        if not isinstance(ref, ProjectRef):
            raise TypeError("terminology assets require a Project reference")
        return self._path("projects", ref.identity.encoded, "terminology")

    def project_data(self, ref: ProjectRef) -> str:
        """Return the fixed, identity-owned Project directory.

        This path is deliberately independent of every external source location
        stored in the Project document.
        """

        if not isinstance(ref, ProjectRef):
            raise TypeError("Project-owned data requires a Project reference")
        return self._path("projects", ref.identity.encoded)

    def project_backup_data(self, ref: ProjectRef) -> str:
        """Return the fixed backup tree owned by one Project identity."""

        if not isinstance(ref, ProjectRef):
            raise TypeError("Project backup data requires a Project reference")
        return self._path("backups", "projects", ref.identity.encoded)

    def guard(self, path: str) -> str:
        canonical = self._filesystem.canonicalize(path)
        try:
            within_root = _within_root(self.root, canonical)
        except ValueError as exc:
            raise PathBoundaryError("persistence path is on a different root") from exc
        if not within_root:
            raise PathBoundaryError("persistence path escapes its authorized root")
        return canonical

    def _path(self, *parts: str) -> str:
        return self.guard(os.path.join(self.root, *parts))


def _publish_durable(filesystem: PersistenceFilesystemPort, ref: EntityRef, stage: str, destination: str) -> None:
    # A Windows handle outside the session lock can briefly deny replacement.
    # Keep the write lease and retry just the verified move, never the command.
    delays = (0.005, 0.010, 0.020) if os.name == "nt" and ref.kind is EntityKind.SESSION else ()
    for attempt in range(len(delays) + 1):
        try:
            filesystem.replace_durable(stage, destination)
            return
        except PermissionError as exc:
            if attempt == len(delays) or getattr(exc, "winerror", None) not in {5, 32}:
                raise
            sleep(delays[attempt])


def staging_replace(
    filesystem: PersistenceFilesystemPort,
    paths: RepositoryPaths,
    ref: EntityRef,
    destination: str,
    data: bytes,
    *,
    token: str,
    purpose: str,
    durable: bool = False,
) -> None:
    destination = paths.guard(destination)
    stage = paths.staging(ref, token, purpose)
    filesystem.make_dirs(os.path.dirname(stage))
    filesystem.make_dirs(os.path.dirname(destination))
    try:
        filesystem.remove(stage, missing_ok=True)
        filesystem.write_bytes(stage, data)
        if filesystem.read_bytes(stage) != data:
            raise AtomicWriteError("staging verification failed")
        with session_record_io(ref, destination):
            if durable:
                _publish_durable(filesystem, ref, stage, destination)
            else:
                filesystem.replace(stage, destination)
    except Exception as exc:
        try:
            filesystem.remove(stage, missing_ok=True)
        except Exception:
            pass
        if isinstance(exc, AtomicWriteError):
            raise
        raise AtomicWriteError(f"atomic replace failed during {purpose}") from exc


def verified_copy(
    filesystem: PersistenceFilesystemPort,
    paths: RepositoryPaths,
    ref: EntityRef,
    destination: str,
    data: bytes,
    *,
    digest: str,
    purpose: str,
) -> bool:
    destination = paths.guard(destination)
    if filesystem.exists(destination):
        if filesystem.read_bytes(destination) != data:
            raise BackupVerificationError(f"existing {purpose} does not match the source hash")
        return False
    staging_replace(
        filesystem,
        paths,
        ref,
        destination,
        data,
        token=digest,
        purpose=purpose,
    )
    try:
        if filesystem.read_bytes(destination) != data:
            raise BackupVerificationError(f"{purpose} verification failed")
    except Exception:
        try:
            filesystem.remove(destination, missing_ok=True)
        except Exception:
            pass
        raise
    return True


def _scope(ref: EntityRef) -> tuple[str, ...]:
    if ref.kind is EntityKind.PROJECT:
        return ("projects",)
    if ref.kind is EntityKind.VARIANT:
        return ("projects", ref.project_id.encoded, "variants")
    return ("sessions",)


__all__ = [
    "FilesystemPort",
    "OsPersistenceFilesystem",
    "PersistenceFilesystemPort",
    "RepositoryPaths",
    "canonical_path_key",
    "session_record_io",
    "staging_replace",
    "verified_copy",
]
