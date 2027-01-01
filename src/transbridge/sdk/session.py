# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One authenticated, explicitly bound connection. Never replay a failed request."""

from threading import Lock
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
    def __init__(self, launch_id: str, transport: Transport):
        self._launch_id = launch_id
        self._transport = transport
        self._lock = Lock()
        self.closed = False

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self._transport.close()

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
            return Record(decode_response(response, request_id=request_id))
        except WorkbenchError as error:
            # The worker may have committed before it reported a timeout or a missing receipt.
            if operation_id is not None:
                error.add_note(f"operation_id={operation_id}")
            raise

    def _exchange(self, payload: bytes, timeout: float) -> bytes:
        with self._lock:
            if self.closed:
                raise WorkbenchError("DISCONNECTED", "连接已关闭。")
            try:
                return self._transport.exchange(payload, timeout=timeout)
            except OSError as exc:
                self.close()
                raise WorkbenchError(
                    "TIMEOUT" if isinstance(exc, TimeoutError) else "DISCONNECTED",
                    "未收到工作台的完整响应，请重新连接。",
                    next_step="用原操作 ID 查询结果，请勿重复提交。",
                ) from None
