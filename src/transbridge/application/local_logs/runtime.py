# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One ordered, bounded detail queue for a desktop process, independent of Qt."""

from collections.abc import Callable
from functools import partial
from pathlib import Path
from queue import Queue
from threading import Event, Lock, Thread

from .guide import ensure_guide

_root: Path | None = None
_incomplete = Event()
_lock = Lock()
_worker: Thread | None = None
_jobs: Queue[tuple[Callable, int] | None] = Queue()
_pending_bytes = 0
_active: set[Callable] = set()
_cleaning: set[Path] = set()


def logging_incomplete() -> bool:
    return _incomplete.is_set()


def report_missing() -> None:
    _incomplete.set()


def log_root() -> Path | None:
    return _root


def _consume() -> None:
    global _pending_bytes
    while (job := _jobs.get()) is not None:
        action, size = job
        try:
            action()
        except Exception:
            # Payloads and exception text may themselves contain credentials.
            # Report via the help entry, never send a failed log back to logging.
            report_missing()
        finally:
            with _lock:
                _pending_bytes -= size
        if _jobs.empty():
            _clean_pending()
    _clean_pending()


def schedule(action: Callable, *, size: int = 0, final: bool = False) -> bool:
    global _worker, _pending_bytes
    with _lock:
        if not final and (_jobs.qsize() >= 4096 or _pending_bytes + size > 64 * 1024**2):
            report_missing()
            return False
        if _worker is None:
            try:
                worker = Thread(target=_consume, name="local-log-writer", daemon=True)
                worker.start()
                _worker = worker
            except (OSError, RuntimeError):
                report_missing()
                return False
        _pending_bytes += size
        _jobs.put((action, size))
        return True


def register(finalize: Callable) -> bool:
    with _lock:
        if len(_active) >= 1024:
            report_missing()
            return False
        _active.add(finalize)
        return True


def unregister(finalize: Callable) -> None:
    with _lock:
        _active.discard(finalize)


def _clean_pending() -> None:
    from .retention import cleanup

    with _lock:
        roots = tuple(_cleaning)
        _cleaning.clear()
    for root in roots:
        try:
            cleanup(root)
        except (OSError, ValueError):
            report_missing()


def request_cleanup(root: Path) -> None:
    # Drain queued finalizers before scanning. A request coalesced with startup
    # must still observe every group whose close has already been enqueued.
    with _lock:
        if root in _cleaning:
            return
        _cleaning.add(root)
    schedule(_clean_pending_if_idle)


def _clean_pending_if_idle() -> None:
    if _jobs.empty():
        _clean_pending()


def configure_logs(root: Path) -> None:
    global _root
    if _root == root:
        return
    if _root is not None:
        shutdown_logs()
    _root = Path(root)
    _incomplete.clear()
    schedule(partial(ensure_guide, _root))
    request_cleanup(_root)


def shutdown_logs() -> None:
    """Drain after the runtime has stopped its producers, including unfinished groups."""
    global _root, _worker
    _root = None
    with _lock:
        active = tuple(_active)
    for finalize in active:
        finalize()
    with _lock:
        worker = _worker
        if worker is not None:
            _jobs.put(None)
    if worker is not None:
        worker.join()
        with _lock:
            _worker = None
