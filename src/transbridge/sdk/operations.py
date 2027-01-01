# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Wait by observing an operation ID. Timeouts neither cancel nor replay commands."""

from dataclasses import dataclass
import math
import time

from .protocol import WorkbenchError
from .session import Session, new_operation_id
from .values import Record


@dataclass(frozen=True, slots=True)
class Operation:
    _session: Session
    result: Record

    @property
    def id(self) -> str:
        return self.result.id

    @property
    def status(self) -> str:
        return self.result.status

    def __getattr__(self, field: str):
        return getattr(self.result, field)

    def wait(self, *, timeout: float = 10.0) -> Record:
        """Return the outcome or raise a structured error."""
        return wait_for_result(self._session, self.result, "history.status", timeout)


def wait_for_result(session: Session, initial: Record, status_method: str, timeout: float) -> Record:
    if not math.isfinite(timeout) or timeout < 0:
        raise ValueError("timeout 必须是有限的非负秒数。")
    deadline = time.monotonic() + timeout
    result = initial
    while result.status in ("pending", "running"):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise WorkbenchError("TIMEOUT", "等待操作超时，操作未自动取消。", next_step="请用原操作 ID 查询结果。")
        result = session.call(
            status_method,
            {"id": initial.id},
            timeout_ms=math.ceil(min(10.0, remaining) * 1000),
            timeout=min(remaining, 35.0),
        )
        if result.status in ("pending", "running"):
            time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
    if result.status == "failed":
        error = result.error
        raise WorkbenchError(
            error.code,
            error.get("message", ""),
            retryable=error.get("retryable", False),
            next_step=error.get("next_step", ""),
        )
    return result


def command(session: Session, method: str, params: dict, operation_id: str | None) -> Operation:
    identifier = new_operation_id() if operation_id is None else operation_id
    return Operation(session, session.call(method, params, operation_id=identifier))


@dataclass(frozen=True, slots=True)
class History:
    _session: Session

    def status(self, id: str) -> Operation:
        return Operation(self._session, self._session.call("history.status", {"id": id}))

    def cancel(self, id: str, *, operation_id: str | None = None) -> Operation:
        return command(self._session, "history.cancel", {"id": id}, operation_id)

    def undo(self, id: str, *, operation_id: str | None = None) -> Operation:
        """Undo an edit immediately, preserving any later changes."""
        return command(self._session, "history.undo", {"id": id}, operation_id)
