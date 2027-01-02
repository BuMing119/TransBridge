# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Discover and follow the current workbench's background actions."""

from dataclasses import dataclass
import time

from .operations import UNCERTAIN, poll_receipt, wait_until_finished
from .protocol import WorkbenchError
from .session import Session, new_operation_id
from .values import Record


def _status(session: Session, identifier: str, timeout: float = 35.0, *, start_request_id: str | None = None) -> Record:
    return poll_receipt(
        session, "tasks.status", identifier, deadline=time.monotonic() + timeout, start_request_id=start_request_id
    )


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
        return wait_until_finished(
            self._snapshot, timeout, lambda remaining: _status(self._session, self.id, remaining)
        )


@dataclass(frozen=True, slots=True)
class Tasks:
    _session: Session

    def actions(self) -> Record:
        """Read the available actions and parameter schemas keyed by action name."""
        return self._session.call("tasks.actions", {})

    def start(self, action: str, params: dict, *, operation_id: str, expected_target: str | None = None) -> Task:
        """Pin to the reviewed context.snapshot().target_id. Save operation_id before sending."""
        request = {"action": action, "params": params}
        if expected_target is not None:
            request["expected_target"] = expected_target
        try:
            receipt = self._session.call("tasks.start", request, operation_id=operation_id)
        except WorkbenchError as error:
            if error.code not in UNCERTAIN or not error.request_id:
                raise
            try:
                receipt = _status(self._session, operation_id, timeout=10.0, start_request_id=error.request_id)
                if receipt.get("action") != action:
                    raise WorkbenchError("INVALID_RESPONSE", "工作台回执与原任务操作不匹配。")
            except WorkbenchError as lookup:
                error.add_note(f"未能核实启动结果（{lookup.code}），未重复提交。")
                raise error from lookup
        return Task(self._session, receipt)

    def status(self, id: str) -> Task:
        return Task(self._session, _status(self._session, id))

    def cancel(self, id: str, *, operation_id: str | None = None) -> Task:
        identifier = new_operation_id() if operation_id is None else operation_id
        try:
            receipt = self._session.call("tasks.cancel", {"id": id}, operation_id=identifier)
        except WorkbenchError as error:
            if error.code not in UNCERTAIN:
                raise
            try:
                receipt = _status(self._session, id, timeout=10.0)
            except WorkbenchError as lookup:
                error.add_note(f"未能核实任务状态（{lookup.code}），未重复取消。")
                raise error from lookup
            # Running is not proof of cancellation. A concurrent commit may have won the race.
            if receipt.get("status") not in {"cancelled", "completed", "failed"}:
                raise
        return Task(self._session, receipt)
