# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bounded-depth inspection and group eviction under the writer and viewer leases."""

from collections.abc import Iterator
from dataclasses import dataclass
import json
import logging
import math
from pathlib import Path
import re
import time

from transbridge.filesystem_paths import extended_path

from .paths import CATEGORIES, assistant_directory
from .protection import LOCK_NAME, READERS_NAME, check_directory, group_lock, plain_file, read_lock
from .session_deletion import is_deleted, retry_markers

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CleanupReport:
    removed: int
    skipped: int
    remaining_bytes: int
    protected: Path | None


@dataclass(frozen=True, slots=True)
class _Group:
    directory: Path
    category: str
    run_id: str
    ended: float
    complete: bool
    deleted: bool
    files: tuple[str, ...]
    size: int
    stamp: tuple[int, int]


def _directories(parent: Path) -> Iterator[Path]:
    try:
        check_directory(parent, parent)
        for path in parent.iterdir():
            try:
                check_directory(parent, path)
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError:
                _logger.debug("Skipping unsafe or unavailable log directory %s", path, exc_info=True)
            else:
                yield path
    except FileNotFoundError:
        return
    except OSError:
        _logger.warning("Cannot list log directory %s", parent, exc_info=True)


def _groups(root: Path) -> Iterator[tuple[str, Path]]:
    for category in CATEGORIES:
        for child in _directories(root / category):
            if category == "assistant":
                for session in _directories(child):
                    for directory in _directories(session):
                        yield category, directory
            else:
                yield category, child


def _allowed(category: str, filename: str) -> bool:
    if filename == "events.jsonl":
        return True
    if category == "application":
        return filename == "runtime.log"
    return (
        category == "translation"
        and filename.casefold() != "summary.log"
        and bool(re.fullmatch(r"[a-zA-Z0-9_-]+\.log", filename))
    )


def _inspect(root: Path, category: str, directory: Path, *, locked: bool = False) -> _Group | None:
    check_directory(root, directory)
    summary = directory / "summary.log"
    stat = plain_file(summary)
    if stat.st_size > 4 * 1024**2:
        return None
    plain_file(directory / LOCK_NAME)
    plain_file(directory / READERS_NAME)
    data = json.loads(summary.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != "transbridge.local.v1" or data.get("category") != category:
        return None
    if not all(isinstance(data.get(key), str) and data[key] for key in ("run_id", "operation", "status")):
        return None
    deleted = False
    if category == "assistant":
        owner, session_id = data.get("owner"), data.get("session_id")
        if not isinstance(owner, str) or not isinstance(session_id, str):
            return None
        if assistant_directory(root, owner, session_id).parts != directory.parent.parts:
            return None
        deleted = is_deleted(root, owner, session_id)
    names = data.get("files")
    if not isinstance(names, list) or not all(isinstance(name, str) and _allowed(category, name) for name in names):
        return None
    started, ended = data.get("started_at"), data["ended_at"]
    if type(started) not in (int, float) or not math.isfinite(started) or type(data.get("complete")) is not bool:
        return None
    if ended is not None and (type(ended) not in (int, float) or not math.isfinite(ended)):
        return None
    if ended is None:
        # A writer can have closed all of its channels between appends. Only a
        # released lease proves an unfinished group is no longer being written.
        if not locked:
            with group_lock(directory, create=False):
                return _inspect(root, category, directory, locked=True)
        ended = max(started, stat.st_mtime)
    size = stat.st_size
    files = []
    complete = data["complete"] and data["ended_at"] is not None
    for name in dict.fromkeys(names):
        try:
            size += plain_file(directory / name).st_size
        except FileNotFoundError:
            complete = False
        else:
            files.append(name)
    return _Group(
        directory,
        category,
        data["run_id"],
        ended,
        complete,
        deleted,
        tuple(files),
        size,
        (stat.st_ino, stat.st_mtime_ns),
    )


def _remove(root: Path, group: _Group) -> bool:
    directory = group.directory
    check_directory(root, directory)
    with group_lock(directory, create=False), read_lock(directory, exclusive=True):
        if _inspect(root, group.category, directory, locked=True) != group:
            return False
        # Keep the manifest until all known data is gone, including after a
        # sharing violation or an interrupted deletion. Never unlink extras.
        for name in (*group.files, "summary.log"):
            plain_file(directory / name)
            (directory / name).unlink()
    for name in (LOCK_NAME, READERS_NAME):
        plain_file(directory / name)
        (directory / name).unlink()
    if not any(directory.iterdir()):
        directory.rmdir()
    return True


def cleanup(
    root: Path, *, now: float | None = None, max_age_seconds: int = 14 * 86400, max_bytes: int = 5 * 1024**3
) -> CleanupReport:
    """Run on a background worker. Each candidate gets at most one removal attempt."""
    root = extended_path(root, force=True)
    cutoff = (time.time() if now is None else now) - max_age_seconds
    removed = skipped = 0
    groups = []
    try:
        check_directory(root, root)
    except OSError:
        _logger.warning("Log cleanup root unavailable %s", root, exc_info=True)
        return CleanupReport(0, 0, 0, None)
    retry_markers(root)
    for category, directory in _groups(root):
        try:
            group = _inspect(root, category, directory)
        except (OSError, ValueError, KeyError, OverflowError, RecursionError):
            skipped += 1
            continue
        if group is not None:
            groups.append(group)
    groups.sort(key=lambda group: (not group.deleted, group.ended, group.directory))
    protected = next(
        (g.directory for g in reversed(groups) if g.complete and not g.deleted and g.category != "application"), None
    )
    remaining = sum(g.size for g in groups)
    for group in groups:
        if group.directory == protected or (not group.deleted and group.ended > cutoff and remaining <= max_bytes):
            continue
        try:
            if _remove(root, group):
                removed += 1
                remaining -= group.size
                continue
        except (OSError, ValueError, KeyError, OverflowError, RecursionError):
            _logger.debug("Deferring log removal %s", group.directory, exc_info=True)
        skipped += 1
    if remaining > max_bytes:
        _logger.info(
            "Log budget exceeded: %d bytes retained, latest complete group %s, skipped %d",
            remaining,
            protected,
            skipped,
        )
    return CleanupReport(removed, skipped, remaining, protected)
