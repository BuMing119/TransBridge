# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""SQLite transaction with error translation for a single project session."""

from __future__ import annotations

import sqlite3
from threading import get_ident
from typing import TYPE_CHECKING, Any

from .connection import translate_sqlite_error

if TYPE_CHECKING:
    from .repository import SqliteTerminologyRepository


class SqliteTerminologyTransaction:
    """Short ``BEGIN IMMEDIATE`` unit used by repository mutations."""

    def __init__(self, repository: SqliteTerminologyRepository) -> None:
        self._session = repository.session
        self.connection = self._session.connection
        self._owner: int | None = None

    def require_active(self, connection) -> None:
        if self._owner != get_ident() or connection is not self.connection or not connection.in_transaction:
            raise RuntimeError("expected an active transaction on this project and thread")

    def __enter__(self) -> SqliteTerminologyTransaction:
        self._session.ensure_writable()
        try:
            self.connection.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            raise translate_sqlite_error(exc, self._session.storage_state) from exc
        self._owner = get_ident()
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: Any) -> bool:
        self._owner = None
        if exc is None:
            try:
                self.connection.commit()
            except sqlite3.Error as commit_error:
                self.connection.rollback()
                raise translate_sqlite_error(commit_error, self._session.storage_state) from commit_error
            return False
        self.connection.rollback()
        if isinstance(exc, sqlite3.Error):
            raise translate_sqlite_error(exc, self._session.storage_state) from exc
        return False
