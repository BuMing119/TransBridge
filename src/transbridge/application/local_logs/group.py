# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Operation-owned log groups and scoped call context."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from time import time
from typing import TextIO
from uuid import uuid4

from transbridge.application.security.diagnostic_logging import diagnostic_credentials
from transbridge.filesystem_paths import extended_path

from . import runtime
from .events import Materials, encode, safe_text, snapshot, split_live_text
from .paths import create_directory
from .protection import group_lock


class LogGroup:
    """Hold one writer lease until the ordered final record, even between file appends."""

    def __init__(self, root: Path | None, name: str, identity: dict) -> None:
        self._root = extended_path(root, force=True) if root and identity["category"] == "assistant" else root
        self._identity = identity
        self._name = name
        self._pending = Lock()
        self._files = ExitStack()
        self._stream: TextIO | None = None
        self._directory: Path | None = None
        self._materials = Materials()
        self._credentials: tuple[str, ...] = ()
        self._failed = False
        self._closed = root is None or not runtime.register(self._interrupt)
        self._summary: Path | None = None
        if not self._closed:
            if identity["category"] in ("translation", "application"):
                # The existing channel writers need their exclusive directory at construction.
                self._open()
            elif not runtime.schedule(self._open):
                self._closed = True
                runtime.unregister(self._interrupt)

    @property
    def enabled(self) -> bool:
        return not self._closed and not self._failed

    @property
    def directory(self) -> Path | None:
        return self._directory

    def mark_incomplete(self) -> None:
        self._failed = True
        runtime.report_missing()

    def protect_credentials(self, *values: str) -> None:
        """Keep exact echo protection scoped to this request, across worker handoffs."""
        with self._pending:
            if not self._closed:
                self._credentials = tuple(dict.fromkeys((*self._credentials, *(v for v in values if v))))

    def protect_text(self, text: str) -> str:
        with diagnostic_credentials(*self._credentials):
            return safe_text(text)

    def split_live_text(self, text: str) -> tuple[str, str]:
        with diagnostic_credentials(*self._credentials):
            return split_live_text(text)

    def _deleted(self) -> bool:
        if self._identity["category"] != "assistant":
            return False
        from .session_deletion import is_deleted

        return is_deleted(self._root, self._identity["owner"], self._identity["session_id"])

    def _open(self) -> None:
        try:
            if self._deleted():
                self._failed = True
                return
            directory = create_directory(
                self._root,
                self._identity["category"],
                self._identity["owner"],
                self._identity["session_id"],
                self._name,
                self._identity["operation"],
                self._identity["run_id"],
            )
            self._files.enter_context(group_lock(directory))
            self._summary = directory / "summary.log"
            self._write_summary("active", None, ("runtime.log",) if self._identity["category"] == "application" else ())
            if self._deleted():
                self._failed = True
                return
            self._directory = directory
        except (OSError, ValueError):
            self.mark_incomplete()
            self._summary = None
            self._files.close()

    def _write_summary(self, status: str, ended: float | None, files: Iterable[str]) -> None:
        summary = self._summary
        if summary is None:
            return
        data = {
            **self._identity,
            "ended_at": ended,
            "status": status,
            "complete": ended is not None and not self._failed,
            "files": (["events.jsonl"] if self._stream is not None or ended is None else []) + list(files),
        }
        text = encode(data) + "\n"
        if ended is None:
            with summary.open("x", encoding="utf-8") as stream:
                stream.write(text)
            return
        # If finalization runs out of space the original incomplete manifest remains valid.
        with NamedTemporaryFile(dir=summary.parent, mode="w", encoding="utf-8", delete_on_close=False) as staging:
            staging.write(text)
            staging.close()
            Path(staging.name).replace(summary)

    def event(self, kind: str, **fields) -> None:
        if self._closed:
            return
        context, metadata = _current.get()
        try:
            with diagnostic_credentials(*self._credentials):
                data = snapshot({**(metadata if context is self else {}), **fields, "kind": kind, "at": time()})
            size = len(encode(data)) * 4
        except (TypeError, ValueError, RecursionError):
            runtime.report_missing()
            self._failed = True
            data = {"kind": "missing", "at": time()}
            size = 128
        with self._pending:
            if not self._closed and not runtime.schedule(partial(self._append, data), size=size):
                self._failed = True

    def request(self, call_id: str, parameters: dict) -> None:
        self.event("request", call_id=call_id, parameters=parameters)

    def _append(self, event: dict) -> None:
        if not self._directory:
            return
        try:
            if self._deleted():
                self._failed = True
                return
            if self._stream is None:
                self._stream = self._files.enter_context((self._directory / "events.jsonl").open("x", encoding="utf-8"))
            self._stream.write(encode(self._materials.pack(event)) + "\n")
            self._stream.flush()
        except (OSError, ValueError, KeyError, TypeError):
            # Subsequent records must not refer to a material that did not reach disk.
            self._directory = None
            self._failed = True
            runtime.report_missing()

    def _interrupt(self) -> None:
        with self._pending:
            if self._closed:
                return
            self._failed = True
        self.close("interrupted")

    def close(self, status: str, *, files: Iterable[str] = ()) -> None:
        with self._pending:
            if self._closed:
                return
            self._closed = True
            finish = partial(self._finish, self.protect_text(status), time(), tuple(files))
            self._credentials = ()
            if not runtime.schedule(finish, final=True):
                finish()
        if runtime.log_root() is not None:
            runtime.request_cleanup(self._root)

    def _finish(self, status: str, ended: float, files: tuple[str, ...]) -> None:
        try:
            with self._files:
                self._write_summary(status, ended, files)
        finally:
            self._materials = Materials()
            runtime.unregister(self._interrupt)


def start_group(
    category: str,
    operation: str,
    *,
    name: str = "",
    run_id: str = "",
    owner: str = "",
    session_id: str = "",
    root: Path | None = None,
) -> LogGroup:
    identity = {
        "format": "transbridge.local.v1",
        "category": category,
        "owner": safe_text(owner),
        "session_id": safe_text(session_id),
        "operation": safe_text(operation),
        "run_id": safe_text(run_id or uuid4().hex),
        "started_at": time(),
    }
    return LogGroup(root if root is not None else runtime.log_root(), safe_text(name), identity)


_disabled = LogGroup(None, "", {})
_current: ContextVar[tuple[LogGroup, dict]] = ContextVar("local_log_context", default=(_disabled, {}))


@contextmanager
def bind_group(group: LogGroup, **metadata) -> Iterator[LogGroup]:
    previous, parent = _current.get()
    token = _current.set((group, {**(parent if previous is group else {}), **metadata}))
    try:
        yield group
    finally:
        _current.reset(token)


def current_group() -> LogGroup:
    return _current.get()[0]
