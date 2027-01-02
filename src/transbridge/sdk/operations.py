# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Wait by observing an operation ID. Timeouts neither cancel nor replay commands."""

from collections.abc import Callable
from dataclasses import dataclass
import math
import time

from .protocol import WorkbenchError
from .session import Session, new_operation_id
from .values import Record

UNCERTAIN = {"TIMEOUT", "DISCONNECTED", "RECEIPT_PENDING"}


def poll_receipt(
    session: Session, method: str, identifier: str, *, deadline: float, start_request_id: str | None = None
) -> Record:
    """Only poll an existing receipt. Never substitute a different grant or resend an effect."""
    if method not in {"history.status", "tasks.status"}:
        raise ValueError("Only receipt lookups may be retried")
    params = {"id": identifier}
    if start_request_id is not None:
        params["start_request_id"] = start_request_id
    recovered = False
    for attempt in range(3):
        if time.monotonic() >= deadline:
            break
        if session.closed:
            session.recover_for_status(deadline)
            recovered = True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            receipt = session.call(
                method,
                params,
                timeout_ms=math.ceil(min(10.0, remaining) * 1000),
                timeout=min(35.0, remaining),
            )
        except WorkbenchError as error:
            interrupted = session.closed and not recovered and error.code in UNCERTAIN
            busy = error.code in {"RECEIPT_PENDING", "TIMEOUT"} or (error.code == "BUSY" and error.retryable)
            if attempt == 2 or not (interrupted if session.closed else busy):
                raise
            time.sleep(min(0.05 * (attempt + 1), max(0.0, deadline - time.monotonic())))
            continue
        if receipt.get("id") != identifier:
            raise WorkbenchError("INVALID_RESPONSE", "工作台回执与原操作不匹配。")
        return receipt
    raise WorkbenchError("TIMEOUT", "等待操作状态超时。")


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
    def observe(remaining: float) -> Record:
        return poll_receipt(session, status_method, initial.id, deadline=time.monotonic() + remaining)

    return wait_until_finished(initial, timeout, observe)


def wait_until_finished(initial: Record, timeout: float, observe: Callable[[float], Record]) -> Record:
    if not math.isfinite(timeout) or timeout < 0:
        raise ValueError("timeout 必须是有限的非负秒数。")
    deadline = time.monotonic() + timeout
    result = initial
    while result.status in ("pending", "running"):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            error = WorkbenchError("TIMEOUT", "等待操作超时，操作未自动取消。")
            error.operation_id = initial.id
            raise error
        try:
            result = observe(remaining)
        except WorkbenchError as error:
            error.operation_id = initial.id
            raise
        if result.status in ("pending", "running"):
            time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
    if result.status == "failed":
        details = result.error
        error = WorkbenchError(
            details.code,
            details.get("message", ""),
            retryable=details.get("retryable", False),
            next_step=details.get("next_step", ""),
        )
        error.operation_id = initial.id
        raise error
    return result


def command(session: Session, method: str, params: dict, operation_id: str | None) -> Operation:
    identifier = new_operation_id() if operation_id is None else operation_id
    try:
        result = session.call(method, params, operation_id=identifier)
    except WorkbenchError as error:
        if (
            method not in {"translation.apply", "history.undo"}
            or error.code not in UNCERTAIN
            or not error.request_id
            or not session.can_poll_history
        ):
            raise
        try:
            result = poll_receipt(
                session, "history.status", identifier, deadline=time.monotonic() + 10, start_request_id=error.request_id
            )
        except WorkbenchError as lookup:
            raise error from lookup
        if result.get("status") not in {"staged", "saved", "superseded", "save_failed", "unchanged"}:
            raise
    return Operation(session, result)


@dataclass(frozen=True, slots=True)
class History:
    _session: Session

    def status(self, id: str) -> Operation:
        record = poll_receipt(self._session, "history.status", id, deadline=time.monotonic() + 35)
        return Operation(self._session, record)

    def cancel(self, id: str, *, operation_id: str | None = None) -> Operation:
        return command(self._session, "history.cancel", {"id": id}, operation_id)

    def undo(self, id: str, *, operation_id: str | None = None) -> Operation:
        """Undo an edit immediately, preserving any later changes."""
        return command(self._session, "history.undo", {"id": id}, operation_id)
