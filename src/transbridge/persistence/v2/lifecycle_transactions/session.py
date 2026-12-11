# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass
from threading import RLock

from transbridge.application.sessions import SessionSnapshot

from ..atomic_documents import AtomicDocumentStore
from ..filesystem import PersistenceFilesystemPort
from ..ids import SessionRef


@dataclass(slots=True)
class _SessionTransaction:
    old: SessionRef | None = None
    candidate: SessionSnapshot | None = None
    staged: bool = False


class SessionLifecycleTransactionStore:
    def __init__(self, root: str, filesystem: PersistenceFilesystemPort) -> None:
        self._documents = AtomicDocumentStore(root, filesystem)
        self._transactions: dict[str, _SessionTransaction] = {}
        self._lock = RLock()

    def begin(self, transaction_id: str) -> None:
        with self._lock:
            if transaction_id in self._transactions:
                raise RuntimeError("duplicate Session transaction")
            self._transactions[transaction_id] = _SessionTransaction()

    def stage_activate(
        self,
        transaction_id: str,
        old: SessionRef | None,
        candidate: SessionSnapshot | None,
    ) -> None:
        with self._lock:
            transaction = self._transactions[transaction_id]
            if transaction.staged:
                raise RuntimeError("Session transaction already has an activation")
            transaction.old = old
            transaction.candidate = candidate
            transaction.staged = True

    def commit(self, transaction_id: str) -> None:
        with self._lock:
            transaction = self._transactions[transaction_id]
            if not transaction.staged:
                raise RuntimeError("cannot commit an empty Session transaction")
            self._documents.write_json(
                "active-session.json",
                {
                    "schema_version": 1,
                    "session_id": (None if transaction.candidate is None else transaction.candidate.ref.identity.value),
                    "revision": None if transaction.candidate is None else transaction.candidate.revision,
                },
                transaction_id,
            )
            self._transactions.pop(transaction_id)

    def rollback(self, transaction_id: str) -> None:
        with self._lock:
            self._transactions.pop(transaction_id, None)
