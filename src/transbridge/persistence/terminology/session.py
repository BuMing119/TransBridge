# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One project connection, one lock and the current storage health."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from threading import RLock
from typing import TYPE_CHECKING, Any

from transbridge.application.terminology.errors import RepositoryConflictError

from .codec import loads
from .connection import StorageMode, TerminologyStorageError, TerminologyStorageReadOnlyError, TerminologyStorageState
from .connection_lifecycle import ProjectTerminologyConnection

if TYPE_CHECKING:
    from .transaction import SqliteTerminologyTransaction


class TerminologySession:
    def __init__(
        self,
        project_id: str,
        connection: ProjectTerminologyConnection,
        state: TerminologyStorageState,
        *,
        lock: RLock,
        transaction: Callable[[], SqliteTerminologyTransaction],
    ) -> None:
        self.project_id = project_id
        self.connection = connection
        self.storage_state = state
        self._lock = lock
        self._transaction = transaction

    @contextmanager
    def read(self) -> Iterator[ProjectTerminologyConnection]:
        with self._lock:
            yield self.connection

    @contextmanager
    def write(self) -> Iterator[SqliteTerminologyTransaction]:
        with self._lock, self._transaction() as tx:
            yield tx

    def decode(self, payload: str, expected_type: type[Any]) -> Any:
        try:
            return loads(payload, expected_type)
        except ValueError as exc:
            self.mark_corrupt("invalid canonical payload", cause=exc)

    def mark_corrupt(self, diagnostic: str, *, cause: BaseException | None = None) -> None:
        self.storage_state = replace(
            self.storage_state,
            mode=StorageMode.READ_ONLY,
            integrity_ok=False,
            diagnostic=diagnostic,
        )
        self.connection.execute("PRAGMA query_only = ON")
        error = TerminologyStorageError("terminology payload is corrupt", self.storage_state)
        if cause is None:
            raise error
        raise error from cause

    def ensure_writable(self) -> None:
        if self.storage_state.mode is StorageMode.READ_ONLY:
            raise TerminologyStorageReadOnlyError("terminology repository is read-only", self.storage_state)

    def require_project(self, project_id: str) -> None:
        if project_id != self.project_id:
            raise RepositoryConflictError("terminology object belongs to another Project database")
