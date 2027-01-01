# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bounded handoff of local, typed work to the owning Qt thread."""

from collections.abc import Callable
from concurrent.futures import Future
from threading import BoundedSemaphore, Event
from time import monotonic

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal, pyqtSlot

from transbridge.sdk.protocol import WorkbenchError


class GuiDispatch(QObject):
    _queued = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._capacity = BoundedSemaphore(16)
        # Qt discards pending MetaCall events when the owner dies. The worker must
        # still terminate even if destruction bypassed the normal revoke path.
        self._closed = Event()
        self.destroyed.connect(self._closed.set, Qt.ConnectionType.DirectConnection)
        self._queued.connect(self._run, Qt.ConnectionType.QueuedConnection)

    @pyqtSlot(object)
    def _run(self, task):
        future, callback, check = task
        self._capacity.release()
        if not future.set_running_or_notify_cancel():
            return
        try:
            check()
            future.set_result(callback())
        except Exception as exc:
            future.set_exception(exc)

    def call[T](self, callback: Callable[[], T], check: Callable[[], None]) -> T:
        check()
        try:
            owner = self.thread()
        except RuntimeError as exc:
            raise WorkbenchError("BINDING_EXPIRED", "工作台已关闭。") from exc
        if QThread.currentThread() == owner:
            return callback()
        if not self._capacity.acquire(blocking=False):
            raise WorkbenchError("BUSY", "工作台请求队列已满。", retryable=True)
        future = Future()
        try:
            self._queued.emit((future, callback, check))
        except RuntimeError as exc:
            self._capacity.release()
            raise WorkbenchError("BINDING_EXPIRED", "工作台已关闭。") from exc
        deadline = monotonic() + 30
        while not future.done():
            try:
                return future.result(timeout=0.03)
            except TimeoutError:
                if future.done():
                    break
            try:
                if self._closed.is_set():
                    raise WorkbenchError("BINDING_EXPIRED", "工作台已关闭。")
                check()
                if monotonic() >= deadline:
                    raise WorkbenchError("TIMEOUT", "工作台响应超时。")
            except Exception:
                if future.cancel():
                    raise
                # A command that already crossed the UI boundary owns its outcome.
                break
        return future.result()
