# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Serialize one window's draft writes without blocking the Qt event loop."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import logging

from PyQt6.QtCore import QObject, pyqtSignal

from transbridge.application.terminology.errors import RepositoryConflictError, RevisionConflictError

from .async_actions import AsyncActionRunner


class DraftWriteDiscarded(RuntimeError):
    """The user explicitly withdrew a write before it started."""


def draft_failure_message(error: object) -> str:
    if isinstance(error, (RevisionConflictError, RepositoryConflictError)):
        return "草稿版本已变化，请重新打开并核对词条。"
    if isinstance(error, OSError):
        return "无法写入草稿，请检查磁盘空间和文件权限。"
    if isinstance(error, ValueError):
        return "请核对术语名称和输入内容后重试。"
    return "请核对草稿中的词条后重试。"


@dataclass(frozen=True)
class _Write:
    command: object
    saved: object = None
    failed: object = None


class DraftWriteQueue(QObject):
    """Serialize accepted writes and expose their lifetime to the close guard."""

    pending_changed = pyqtSignal(int)
    drained = pyqtSignal(bool)

    def __init__(self, parent=None, *, on_started, on_saved, on_error=None):
        super().__init__(parent)
        self._on_started = on_started
        self._on_saved = on_saved
        self._on_error = on_error
        self._commands = deque()
        self._running = False
        self._current = None
        self.last_error = None
        self.failure_count = 0
        self.last_unhandled_error = None
        self._closed = False
        self._runner = AsyncActionRunner(self, on_error=self._failed)
        self.destroyed.connect(self._runner.close)

    @property
    def pending_count(self) -> int:
        return len(self._commands) + int(self._running)

    def submit(self, command, *, on_saved=None, on_error=None) -> None:
        if self._closed:
            return
        if not self.pending_count:
            self.last_error = None
            self.failure_count = 0
            self.last_unhandled_error = None
        self._commands.append(_Write(command, on_saved, on_error))
        self.pending_changed.emit(self.pending_count)
        self._start_next()

    def discard_pending(self) -> None:
        """Explicitly withdraw waiting operations; never interrupt an active commit."""
        discarded = tuple(self._commands)
        self._commands.clear()
        for write in discarded:
            if write.failed is not None:
                write.failed(DraftWriteDiscarded("已按要求放弃尚未开始的修改。"))
        self.pending_changed.emit(self.pending_count)

    def close(self) -> None:
        self._closed = True
        self._commands.clear()
        self._runner.close()

    def _start_next(self) -> None:
        if self._closed or self._running or not self._commands:
            return
        self._running = True
        self._current = self._commands.popleft()
        self._on_started()
        self._runner.run(self._current.command, self._saved)

    def _saved(self, value) -> None:
        if not self._closed:
            self._on_saved(value)
            if self._current.saved is not None:
                self._current.saved(value)
            self._settled()

    def _failed(self, error) -> None:
        if not self._closed:
            logging.getLogger(__name__).error("Terminology draft write failed", exc_info=error)
            self.last_error = error
            self.failure_count += 1
            if self._current.failed is not None:
                self._current.failed(error)
            else:
                self.last_unhandled_error = error
                if self._on_error is not None:
                    self._on_error(error)
            self._settled()

    def _settled(self) -> None:
        self._running = False
        self._current = None
        if self._commands:
            self._start_next()
            self.pending_changed.emit(self.pending_count)
        else:
            self.pending_changed.emit(0)
            self.drained.emit(not self.failure_count)
