# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Message-mode Windows pipe client. No serialization or command interpretation."""

from __future__ import annotations

import math
from multiprocessing import AuthenticationError
from multiprocessing.connection import answer_challenge, deliver_challenge
import os
import re
from threading import Lock
from time import monotonic

from .protocol import MAX_FRAME, PIPE_IDLE_SECONDS

if os.name == "nt":
    import _overlapped
    import _winapi


AUTH_TIMEOUT = 3.0
# FILE_GENERIC_READ | FILE_GENERIC_WRITE without FILE_CREATE_PIPE_INSTANCE.
PIPE_ACCESS = 0x12019B


def validate_launch_id(launch_id: str) -> None:
    if not isinstance(launch_id, str) or not re.fullmatch("[0-9a-f]{32}", launch_id):
        raise ValueError("Invalid workbench launch identifier")


def pipe_name(launch_id: str) -> str:
    validate_launch_id(launch_id)
    return rf"\\.\pipe\TransBridge.Workbench.{launch_id}"


def validate_secret(secret: bytes) -> None:
    if not isinstance(secret, bytes) or len(secret) != 32:
        raise ValueError("A 32-byte workbench key is required")


def _milliseconds(deadline: float | None) -> int:
    if deadline is None:
        return _winapi.INFINITE
    return max(0, math.ceil((deadline - monotonic()) * 1000))


class PipeFrames:
    """Single I/O owner. Another thread can wake a blocked accept, read or write."""

    def __init__(self, handle: int):
        self._handle = handle
        self._lock = Lock()
        self.deadline: float | None = None
        self._stop = _overlapped.CreateEvent(None, True, False, None)

    def cancel(self) -> None:
        with self._lock:
            if self._stop is not None:
                _overlapped.SetEvent(self._stop)

    def close(self) -> None:
        with self._lock:
            if self._stop is not None:
                _winapi.CloseHandle(self._stop)
                self._stop = None
                _winapi.CloseHandle(self._handle)

    def check_active(self) -> None:
        if self._stop is None or _winapi.WaitForSingleObject(self._stop, 0) == _winapi.WAIT_OBJECT_0:
            raise ConnectionAbortedError("Workbench pipe closed")
        if self.deadline is not None and monotonic() >= self.deadline:
            raise TimeoutError("Workbench pipe timed out")

    def wait(self, operation: _winapi.Overlapped) -> int:
        try:
            result = _winapi.WaitForMultipleObjects([self._stop, operation.event], False, _milliseconds(self.deadline))
            if result == _winapi.WAIT_TIMEOUT:
                raise TimeoutError("Workbench pipe timed out")
            if result != _winapi.WAIT_OBJECT_0 + 1:
                raise ConnectionAbortedError("Workbench pipe closed")
        except BaseException:
            # Keep the buffers alive until the kernel has finished cancelling I/O.
            operation.cancel()
            try:
                operation.GetOverlappedResult(True)
            except OSError as exc:
                if exc.winerror not in (_winapi.ERROR_OPERATION_ABORTED, _winapi.ERROR_BROKEN_PIPE):
                    raise
            raise
        count, error = operation.GetOverlappedResult(True)
        if error == _winapi.ERROR_MORE_DATA:
            raise ConnectionError("Workbench frame too large")
        if error:
            raise OSError(error, "Workbench pipe I/O failed")
        return count

    def send_bytes(self, data: bytes) -> None:
        if not isinstance(data, bytes) or len(data) > MAX_FRAME:
            raise ValueError("Invalid workbench frame")
        self.check_active()
        operation, _ = _winapi.WriteFile(self._handle, data, overlapped=True)
        if self.wait(operation) != len(data):
            raise ConnectionError("Incomplete workbench frame")

    def recv_bytes(self, maxlength: int = MAX_FRAME) -> bytes:
        self.check_active()
        operation, _ = _winapi.ReadFile(self._handle, min(maxlength, MAX_FRAME), overlapped=True)
        self.wait(operation)
        return operation.getbuffer()

    def authenticate(self, secret: bytes, *, server: bool, deadline: float | None = None) -> None:
        self.deadline = monotonic() + AUTH_TIMEOUT
        if deadline is not None:
            self.deadline = min(self.deadline, deadline)
        try:
            if server:
                deliver_challenge(self, secret)
                answer_challenge(self, secret)
            else:
                answer_challenge(self, secret)
                deliver_challenge(self, secret)
        except AuthenticationError:
            # The standard library may include peer-provided bytes in the message.
            raise PermissionError("Workbench authentication failed") from None


class PipeClient:
    def __init__(self, frames: PipeFrames):
        self._frames = frames
        self._exchange = Lock()

    def exchange(self, payload: bytes, *, timeout: float = 35.0) -> bytes:
        if not 0 < timeout <= PIPE_IDLE_SECONDS:
            raise ValueError("Invalid workbench request timeout")
        with self._exchange:
            self._frames.deadline = monotonic() + timeout
            try:
                self._frames.send_bytes(payload)
                return self._frames.recv_bytes()
            except BaseException:
                # Never consume a late response as the next request's reply.
                self._frames.close()
                raise

    def close(self) -> None:
        self._frames.cancel()
        with self._exchange:
            self._frames.close()


def _open(name: str, deadline: float | None = None) -> int:
    limit = monotonic() + 2.0
    deadline = limit if deadline is None else min(limit, deadline)
    # SECURITY_SQOS_PRESENT | SECURITY_ANONYMOUS prevents server impersonation.
    flags = _winapi.FILE_FLAG_OVERLAPPED | 0x00100000
    while True:
        try:
            return _winapi.CreateFile(name, PIPE_ACCESS, 0, 0, _winapi.OPEN_EXISTING, flags, 0)
        except OSError as exc:
            if exc.winerror != _winapi.ERROR_PIPE_BUSY:
                raise
            remaining = _milliseconds(deadline)
            if not remaining:
                raise TimeoutError("Workbench pipe busy") from exc
            _winapi.WaitNamedPipe(name, remaining)


def connect_pipe(launch_id: str, secret: bytes, *, deadline: float | None = None) -> PipeClient:
    validate_secret(secret)
    name = pipe_name(launch_id)
    if os.name != "nt":
        raise OSError("Windows named pipes required")
    handle = _open(name, deadline)
    try:
        _winapi.SetNamedPipeHandleState(handle, _winapi.PIPE_READMODE_MESSAGE, None, None)
        frames = PipeFrames(handle)
    except BaseException:
        _winapi.CloseHandle(handle)
        raise
    try:
        frames.authenticate(secret, server=False, deadline=deadline)
        return PipeClient(frames)
    except BaseException:
        frames.close()
        raise
