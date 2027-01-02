# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One authenticated, explicitly bound connection. Never replay a failed request."""

from collections.abc import Callable
from threading import Lock
from time import monotonic
from typing import Protocol
from uuid import uuid4

from .protocol import WorkbenchError, decode_response, encode_request
from .values import Record


class Transport(Protocol):
    def exchange(self, payload: bytes, *, timeout: float) -> bytes: ...
    def close(self) -> None: ...


def new_operation_id() -> str:
    """Save this ID before sending a command so its outcome can be checked after disconnect."""
    return uuid4().hex


class Session:
    def __init__(
        self, launch_id: str, transport: Transport, *, reconnect: Callable[[str, float], Transport] | None = None
    ):
        self._launch_id = launch_id
        self._transport = transport
        self._reconnect = reconnect
        self._lock = Lock()
        self._closed = False
        self._interrupted = False
        self.can_poll_history = False

    @property
    def closed(self) -> bool:
        return self._closed or self._interrupted

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            if not self._interrupted:
                self._transport.close()

    def recover_for_status(self, deadline: float) -> None:
        """Reopen only a broken transport, with the original grant and no implicit target change."""
        with self._lock:
            if not self.closed:
                return
            if self._closed or self._reconnect is None:
                raise WorkbenchError("DISCONNECTED", "连接已关闭。")
            transport = self._reconnect(self._launch_id, deadline)
            try:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise WorkbenchError("TIMEOUT", "等待任务状态超时，未取消任务。")
                Session(self._launch_id, transport).call("hello", {}, timeout=min(remaining, 35.0))
            except BaseException:
                transport.close()
                raise
            self._transport = transport
            self._interrupted = False
            if self._closed:
                transport.close()
                raise WorkbenchError("DISCONNECTED", "连接已关闭。")

    def call(
        self,
        method: str,
        params: dict,
        *,
        operation_id: str | None = None,
        timeout_ms: int = 10000,
        timeout: float = 35.0,
    ) -> Record:
        request_id = uuid4().hex
        payload = encode_request(
            method,
            params,
            grant_id=self._launch_id,
            request_id=request_id,
            operation_id=operation_id,
            timeout_ms=timeout_ms,
        )
        try:
            response = self._exchange(payload, timeout)
            result = Record(decode_response(response, request_id=request_id))
            if method == "hello":
                self.can_poll_history = "history.status" in result.get("capabilities", ())
            return result
        except WorkbenchError as error:
            # The worker may have committed before it reported a timeout or a missing receipt.
            error.request_id = request_id
            if operation_id is not None:
                error.operation_id = operation_id
                error.add_note(f"operation_id={operation_id}")
            raise

    def _exchange(self, payload: bytes, timeout: float) -> bytes:
        with self._lock:
            if self.closed:
                raise WorkbenchError("DISCONNECTED", "连接已关闭。")
            try:
                return self._transport.exchange(payload, timeout=timeout)
            except OSError as exc:
                self._interrupted = True
                self._transport.close()
                raise WorkbenchError(
                    "TIMEOUT" if isinstance(exc, TimeoutError) else "DISCONNECTED",
                    "连接中断，未收到完整响应，执行结果未知。",
                ) from None
