# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One local, authenticated Windows pipe instance per workbench launch."""

from __future__ import annotations

from collections.abc import Callable
import ctypes
from ctypes import wintypes
import logging
import os
from threading import Event, Lock, Thread, current_thread
from time import monotonic

from transbridge.sdk._pipe import PIPE_ACCESS, PipeFrames, pipe_name, validate_secret
from transbridge.sdk._pipe_security import current_user_sid, security_attributes
from transbridge.sdk.protocol import PIPE_IDLE_SECONDS

if os.name == "nt":
    import _winapi

    _disconnect = ctypes.WinDLL("kernel32", use_last_error=True).DisconnectNamedPipe
    _disconnect.argtypes = [wintypes.HANDLE]
    _disconnect.restype = wintypes.BOOL


_LOG = logging.getLogger(__name__)
_PIPE_REJECT_REMOTE_CLIENTS = 0x8


def _create_listener(name: str) -> int:
    if os.name != "nt":
        raise OSError("Windows named pipes required")
    flags = _winapi.PIPE_ACCESS_DUPLEX | _winapi.FILE_FLAG_FIRST_PIPE_INSTANCE | _winapi.FILE_FLAG_OVERLAPPED
    mode = _winapi.PIPE_TYPE_MESSAGE | _winapi.PIPE_READMODE_MESSAGE | _PIPE_REJECT_REMOTE_CLIENTS
    with security_attributes(f"D:P(A;;0x{PIPE_ACCESS:x};;;{current_user_sid()})") as attr:
        return _winapi.CreateNamedPipe(name, flags, mode, 1, 65536, 65536, 50, ctypes.addressof(attr.contents))


class PipeServer:
    """Only transport I/O happens here. Callbacks run on the serving thread."""

    def __init__(
        self,
        launch_id: str,
        secret: bytes,
        handler: Callable[[bytes], bytes],
        *,
        on_connect: Callable[[], None],
        on_disconnect: Callable[[], None],
        on_failure: Callable[[], None] | None = None,
    ):
        self._name = pipe_name(launch_id)
        validate_secret(secret)
        self._secret = secret
        self._handler = handler
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect
        self._on_failure = on_failure
        self._lock = Lock()
        self._stop = Event()
        self._thread: Thread | None = None
        self._frames: PipeFrames | None = None

    def start(self) -> None:
        with self._lock:
            if self._thread is not None or self._stop.is_set():
                raise RuntimeError("Workbench pipe server cannot be restarted")
            handle = _create_listener(self._name)
            try:
                self._frames = PipeFrames(handle)
                self._thread = Thread(
                    target=self._serve, args=(handle, self._frames), name="workbench-ipc", daemon=True
                )
                self._thread.start()
            except BaseException:
                if self._frames is not None:
                    self._frames.close()
                else:
                    _winapi.CloseHandle(handle)
                self._thread = None
                self._stop.set()
                raise

    def close(self) -> None:
        with self._lock:
            self._stop.set()
            if self._frames is not None:
                self._frames.cancel()
            thread = self._thread
        if thread is not None and thread is not current_thread():
            # A request handler may still be waiting for its own cancellation.
            thread.join(timeout=0.2)

    def _serve(self, handle: int, frames: PipeFrames) -> None:
        try:
            while not self._stop.is_set():
                frames.deadline = None
                try:
                    frames.wait(_winapi.ConnectNamedPipe(handle, overlapped=True))
                    self._session(frames)
                except OSError as exc:
                    # A peer can disconnect before accepting, during auth or between frames.
                    if not self._stop.is_set():
                        _LOG.debug("Workbench peer disconnected (%s)", type(exc).__name__)
                if not self._stop.is_set() and not _disconnect(handle):
                    raise ctypes.WinError(ctypes.get_last_error())
        except Exception as exc:
            _LOG.error("Workbench pipe listener stopped (%s)", type(exc).__name__)
        finally:
            try:
                frames.close()
            finally:
                if not self._stop.is_set() and self._on_failure is not None:
                    self._on_failure()

    def _session(self, frames: PipeFrames) -> None:
        frames.authenticate(self._secret, server=True)
        frames.check_active()
        self._on_connect()
        try:
            while not self._stop.is_set():
                frames.deadline = monotonic() + PIPE_IDLE_SECONDS
                request = frames.recv_bytes()
                frames.check_active()
                try:
                    response = self._handler(request)
                except Exception as exc:
                    _LOG.error("Workbench request failed (%s)", type(exc).__name__)
                    return
                if self._stop.is_set():
                    return
                frames.deadline = monotonic() + 5.0
                frames.send_bytes(response)
        finally:
            self._on_disconnect()
