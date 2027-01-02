# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One synchronous JSONL caller at a time per Codex app-server process."""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
import json
import logging
import math
import os
from queue import Empty, Full, Queue
import subprocess
import threading
import time
from typing import IO, Self

from transbridge.application.translation.ai_request_budget import AiRequestCancelledError, EventState

from .errors import CodexError

_LOG = logging.getLogger(__name__)
_POLL = 0.05
_MAX_LINE = 16 * 1024 * 1024
_MAX_PENDING = 1024


class CodexRpcError(CodexError):
    """Transport failure with no server output or request payload in the message."""


class UnsupportedRpc(CodexRpcError):
    """The CLI rejected a method or its parameters."""


def _validate_timeout(timeout: float) -> None:
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Codex timeout must be finite and positive")


class CodexRpc:
    """Keep process and protocol IDs across exclusive, independently timed requests."""

    def __init__(
        self, *, command: Sequence[str], cwd: str, env: dict[str, str], timeout: float, cancelled: EventState
    ) -> None:
        _validate_timeout(timeout)
        self._command = command
        self._cwd = cwd
        self._env = env
        self._timeout = timeout
        self._cancelled = cancelled
        self._stopping = threading.Event()
        self._incoming: Queue[bytes | CodexRpcError] = Queue(maxsize=32)
        self._outgoing: Queue[tuple[bytes, Queue[bool], bool] | None] = Queue()
        self._pending: deque[dict] = deque()
        self._request_id = 0

    def __enter__(self) -> Self:
        if hasattr(self, "_process"):
            raise CodexRpcError("A Codex app-server context cannot be entered twice")
        self._deadline = time.monotonic() + self._timeout
        self._remaining()
        try:
            self._process = subprocess.Popen(
                self._command,
                cwd=self._cwd,
                env=self._env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except OSError as exc:
            raise CodexRpcError("Cannot start Codex app-server. Check the Codex CLI installation.") from exc

        # A server that neither consumes stdin nor produces a newline must still
        # be cancellable. Each worker owns and closes its own buffered pipe.
        self._reader = threading.Thread(target=self._read, args=(self._process.stdout,), daemon=True)
        self._writer = threading.Thread(target=self._write, args=(self._process.stdin,), daemon=True)
        try:
            self._reader.start()
            self._writer.start()
        except RuntimeError:
            self._close()
            raise
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self._close()

    def is_alive(self) -> bool:
        """Check process and pipe liveness independently of the previous deadline."""
        return (
            not self._stopping.is_set()
            and hasattr(self, "_process")
            and self._process.poll() is None
            and self._reader.is_alive()
            and self._writer.is_alive()
        )

    def begin_request(self, *, timeout: float, cancelled: EventState) -> None:
        """Rebind after a completed exchange. The caller must own the connection exclusively."""
        _validate_timeout(timeout)
        if not self.is_alive():
            raise CodexRpcError("Codex app-server connection is not running")
        self._deadline = time.monotonic() + timeout
        self._cancelled = cancelled
        self._remaining()
        self._pending.clear()
        # This is the only consumer. Check the bounded backlog through the usual
        # protocol guards so stale notifications cannot hide a request or login change.
        for _ in range(self._incoming.qsize()):
            if "method" not in self._next():
                raise CodexRpcError("Unexpected Codex app-server reply between requests")

    def _close(self) -> None:
        self._stopping.set()
        self._outgoing.put(None)
        try:
            # Closing stdin normally gives app-server time to finish shutdown.
            self._process.wait(timeout=0.3)
        except subprocess.TimeoutExpired:
            self._process.kill()
            try:
                self._process.wait(timeout=1)
            except subprocess.TimeoutExpired as exc:
                raise CodexRpcError("Codex app-server did not exit after being killed") from exc
        for worker, pipe in ((self._reader, self._process.stdout), (self._writer, self._process.stdin)):
            if worker.ident is None:
                # The worker may have failed to start, leaving its pipe unowned.
                pipe.close()
            if worker.is_alive():
                worker.join(timeout=0.2)
                if worker.is_alive():
                    _LOG.warning("Codex app-server pipe remained open after process exit")

    def _read(self, stream: IO[bytes]) -> None:
        with stream:
            while not self._stopping.is_set():
                try:
                    line = stream.readline(_MAX_LINE + 1)
                except OSError:
                    self._deliver(CodexRpcError("Cannot read Codex app-server stdout"))
                    return
                if not line:
                    self._deliver(CodexRpcError("Codex app-server closed stdout unexpectedly"))
                    return
                if len(line) > _MAX_LINE or not line.endswith(b"\n"):
                    self._deliver(CodexRpcError("Oversized or incomplete Codex app-server response"))
                    return
                self._deliver(line)

    def _deliver(self, item: bytes | CodexRpcError) -> None:
        while not self._stopping.is_set():
            try:
                self._incoming.put(item, timeout=_POLL)
                return
            except Full:
                continue

    def _write(self, stream: IO[bytes]) -> None:
        # Closing a broken buffered Windows pipe can fail a second time on
        # flush. Report the failed write to the waiting caller exactly once.
        job = None
        try:
            with stream:
                while (job := self._outgoing.get()) is not None:
                    data, receipt, urgent = job
                    if not urgent and (self._cancelled.is_set() or time.monotonic() >= self._deadline):
                        receipt.put(False)
                        continue
                    stream.write(data)
                    stream.flush()
                    receipt.put(True)
        except OSError:
            if job is not None:
                job[1].put(False)
            else:
                _LOG.warning("Failed to close Codex app-server stdin")

    def _remaining(self) -> float:
        if self._stopping.is_set():
            raise CodexRpcError("Codex app-server context is closed")
        if self._cancelled.is_set():
            raise AiRequestCancelledError("Codex request cancelled")
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Codex app-server request timed out")
        return remaining

    def _wait[T](self, queue: Queue[T]) -> T:
        while True:
            try:
                item = queue.get(timeout=min(_POLL, self._remaining()))
            except Empty:
                continue
            self._remaining()
            return item

    def _send(self, message: dict, *, urgent: bool = False) -> None:
        if not urgent:
            self._remaining()
            if not self._writer.is_alive():
                raise CodexRpcError("Codex app-server stdin is closed")
        data = (json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        receipt: Queue[bool] = Queue()
        self._outgoing.put((data, receipt, urgent))
        if urgent:
            # Denials and interrupts are best effort even after cancellation.
            try:
                sent = receipt.get(timeout=0.2)
            except Empty:
                sent = False
            if not sent:
                _LOG.warning("Could not send Codex app-server control frame before shutdown")
        elif not self._wait(receipt):
            raise CodexRpcError("Cannot write Codex app-server stdin")

    def _next(self) -> dict:
        line = self._wait(self._incoming)
        if isinstance(line, CodexRpcError):
            raise line
        try:
            message = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):
            raise CodexRpcError("Invalid JSON from Codex app-server") from None
        if not isinstance(message, dict):
            raise CodexRpcError("Expected a JSON object from Codex app-server")
        if "method" in message:
            if "id" in message:
                if type(message["id"]) in (int, str):
                    self._send(
                        {"id": message["id"], "error": {"code": -32601, "message": "Method not supported"}},
                        urgent=True,
                    )
                raise CodexRpcError("Codex app-server requested an unsupported client action")
            if not isinstance(message["method"], str) or not isinstance(message.get("params", {}), dict):
                raise CodexRpcError("Invalid notification from Codex app-server")
            if message["method"] == "account/updated" and message.get("params", {}).get("authMode") != "chatgpt":
                raise CodexError("Codex 登录状态已改变，请使用 ChatGPT 重新登录。")
        return message

    def call(self, method: str, params: dict) -> dict:
        self._request_id += 1
        self._send({"id": self._request_id, "method": method, "params": params})
        while True:
            message = self._next()
            if "method" in message:
                if len(self._pending) >= _MAX_PENDING:
                    raise CodexRpcError("Too many notifications before Codex app-server reply")
                self._pending.append(message)
                continue
            if type(message.get("id")) is not int or message["id"] != self._request_id:
                raise CodexRpcError(f"Unexpected Codex app-server response ID for {method}")
            if "error" in message:
                error = message["error"]
                code = error.get("code") if isinstance(error, dict) else None
                detail = f" ({code})" if type(code) is int else ""
                failure = UnsupportedRpc if code in (-32601, -32602) else CodexRpcError
                raise failure(f"Codex app-server {method} failed{detail}")
            if not isinstance(message.get("result"), dict):
                raise CodexRpcError(f"Invalid Codex app-server result for {method}")
            return message["result"]

    def notify(self, method: str, params: dict | None = None) -> None:
        message: dict = {"method": method}
        if params is not None:
            message["params"] = params
        self._send(message)

    def receive(self) -> dict:
        self._remaining()
        if self._pending:
            return self._pending.popleft()
        message = self._next()
        if "method" not in message:
            raise CodexRpcError("Unexpected Codex app-server reply while awaiting notification")
        return message

    def interrupt(self, thread_id: str, turn_id: str) -> None:
        self._request_id += 1
        self._send(
            {"id": self._request_id, "method": "turn/interrupt", "params": {"threadId": thread_id, "turnId": turn_id}},
            urgent=True,
        )
