# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Share the decision to stop sending files across a batch and its 413 branches."""

from collections.abc import Callable
from threading import Event

from transbridge.application.file_upload import FileReceipt


class UploadStop:
    def __init__(self, cancelled: Callable[[], bool], check_current: Callable[[], None]):
        self._cancelled = cancelled
        self._check_current = check_current
        self._port_cancelled = False
        self.event = Event()
        self._reason = "账号权限或请求限流未恢复，后续文件未上传。"

    def check_current(self) -> None:
        try:
            self._check_current()
        except Exception as exc:
            if not self.is_stopped():
                self._reason = f"本地工程或目标已变化，后续文件未上传：{exc}"
            self.event.set()
            raise

    def cancelled(self) -> bool:
        return self._port_cancelled or self._cancelled()

    def observe(self, receipt: FileReceipt) -> None:
        # Admission also reports cancellation when another pipeline stopped.
        # Keep that original reason distinct from a cancellation by the port.
        if receipt.http_status in {401, 403, 429}:
            self.event.set()
        elif receipt.status == "cancelled" and not self.event.is_set():
            self._port_cancelled = True
            self.event.set()

    def is_stopped(self) -> bool:
        return self.event.is_set() or self.cancelled()

    def global_reason(self) -> str:
        return self._reason if self.event.is_set() and not self.cancelled() else ""

    def unsent(self, path: str) -> FileReceipt:
        if self.cancelled():
            return FileReceipt(path, "cancelled", "已取消后续文件。")
        return FileReceipt(path, "skipped", self._reason)
