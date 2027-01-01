# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Discover and follow the current workbench's long-running mod actions."""

from dataclasses import dataclass

from .operations import wait_for_result
from .session import Session, new_operation_id
from .values import Record


@dataclass(frozen=True, slots=True)
class Task:
    """A snapshot of one task. Poll by ID or wait for the full terminal record."""

    _session: Session
    _snapshot: Record

    @property
    def id(self) -> str:
        return self._snapshot.id

    @property
    def status(self) -> str:
        return self._snapshot.status

    def __getattr__(self, field: str):
        return getattr(self._snapshot, field)

    def wait(self, *, timeout: float = 10.0) -> Record:
        """Return the final snapshot, raising WorkbenchError on failure or timeout without cancelling."""
        return wait_for_result(self._session, self._snapshot, "tasks.status", timeout)


@dataclass(frozen=True, slots=True)
class Tasks:
    _session: Session

    def actions(self) -> Record:
        """Read the available actions and parameter schemas keyed by action name."""
        return self._session.call("tasks.actions", {})

    def start(self, action: str, params: dict, *, operation_id: str) -> Task:
        """Save operation_id before starting the action so it can be queried after a disconnect."""
        request = {"action": action, "params": params}
        return Task(self._session, self._session.call("tasks.start", request, operation_id=operation_id))

    def status(self, id: str) -> Task:
        return Task(self._session, self._session.call("tasks.status", {"id": id}))

    def cancel(self, id: str, *, operation_id: str | None = None) -> Task:
        identifier = new_operation_id() if operation_id is None else operation_id
        return Task(self._session, self._session.call("tasks.cancel", {"id": id}, operation_id=identifier))
