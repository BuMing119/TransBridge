# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exclusive stdio connections shared only by views of one Codex client."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
import logging
import math
from threading import Condition, Timer, current_thread
import time

from transbridge.application.translation.ai_request_budget import AiRequestCancelledError, EventState
from transbridge.config.workflow_service import CODEX_MAX_CONCURRENT

from .rpc import CodexRpc


class ServerProcess:
    """One initialized server and the thread identities it has already used."""

    def __init__(self) -> None:
        self.resources = ExitStack()
        self.rpc: CodexRpc | None = None
        self.thread_ids: set[str] = set()

    def close(self) -> None:
        self.rpc = None
        self.thread_ids.clear()
        self.resources.close()


class CodexProcessPool:
    """Never multiplex turns on a pipe. Errors retire just the borrowed process."""

    def __init__(self, *, idle_seconds: float = 60) -> None:
        self._idle_seconds = idle_seconds
        self._condition = Condition()
        self._active = 0
        self._idle: dict[ServerProcess, Timer] = {}
        self._closed = False

    def _take(self, cancelled: EventState, deadline: float) -> ServerProcess:
        with self._condition:
            while True:
                if cancelled.is_set():
                    raise AiRequestCancelledError("Codex request cancelled")
                if self._closed:
                    raise RuntimeError("Codex client is closed")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Timed out waiting for a Codex process")
                if self._active < CODEX_MAX_CONCURRENT:
                    self._active += 1
                    if not self._idle:
                        return ServerProcess()
                    process, timer = self._idle.popitem()
                    timer.cancel()
                    return process
                self._condition.wait(min(remaining, 0.05))

    @contextmanager
    def borrow(self, *, timeout: float, cancelled: EventState) -> Iterator[ServerProcess]:
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Codex timeout must be finite and positive")
        process = self._take(cancelled, time.monotonic() + timeout)
        reuse = False
        try:
            if process.rpc is not None:
                if process.rpc.is_alive():
                    process.rpc.begin_request(timeout=timeout, cancelled=cancelled)
                else:
                    process.close()
            yield process
            reuse = process.rpc is not None and not cancelled.is_set()
        finally:
            self._release(process, reuse=reuse)

    def _release(self, process: ServerProcess, *, reuse: bool) -> None:
        try:
            with self._condition:
                if reuse and not self._closed:
                    timer = Timer(self._idle_seconds, self._expire, args=(process,))
                    timer.daemon = True
                    try:
                        timer.start()
                    except RuntimeError:
                        # There is no safe way to keep an idle process without a cleanup timer.
                        logging.getLogger(__name__).exception("Could not schedule Codex idle cleanup")
                    else:
                        self._idle[process] = timer
                        return
            process.close()
        finally:
            with self._condition:
                self._active -= 1
                self._condition.notify_all()

    def _expire(self, process: ServerProcess) -> None:
        with self._condition:
            # A cancelled timer can race with a subsequent borrow and return.
            if self._idle.get(process) is not current_thread():
                return
            del self._idle[process]
        process.close()

    def close(self) -> None:
        with self._condition:
            self._closed = True
            self._condition.notify_all()
        self.release_idle()

    def release_idle(self) -> None:
        with self._condition:
            idle, self._idle = self._idle, {}
        with ExitStack() as cleanup:
            for process, timer in idle.items():
                timer.cancel()
                cleanup.callback(process.close)
