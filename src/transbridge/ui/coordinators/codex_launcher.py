# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Open Codex once the local workspace and the listener are both ready."""

from time import monotonic

from PyQt6.QtCore import QObject, Qt, QTimer, QUrl, pyqtSlot
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QMessageBox

from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.workers import ApiWorker

from .codex_launch import CodexLaunch, prepare_launch, prompt_template_for


class CodexLauncher(QObject):
    def __init__(self, bridge, parent, *, locale_service=None):
        super().__init__(parent)
        self._bridge = bridge
        self._locale_service = locale_service
        self._bridge.status_changed.connect(self._status_changed)
        self._worker = None
        self._pending: CodexLaunch | None = None
        self._warning: QMessageBox | None = None
        self._ready_timer = QTimer(self)
        self._ready_timer.setSingleShot(True)
        self._ready_timer.timeout.connect(self._try_open)
        self._deadline = 0.0

    def open(self):
        if self._ready_timer.isActive() or self._worker is not None or self._pending is not None:
            return
        self._clear_warning()
        self._deadline = monotonic() + 10
        self._try_open()

    def _try_open(self):
        if getattr(self.parent(), "close_pending", False):
            return
        try:
            launch_id = self._bridge.start()
        except WorkbenchError as error:
            if error.retryable and monotonic() < self._deadline:
                self._ready_timer.start(100)
                return
            self._warn(error.message)
            return
        project = self._bridge.describe()
        self._worker = ApiWorker(
            prepare_launch,
            project["project_id"],
            launch_id,
            project["project"],
            prompt_template_for(self._locale_service, has_project=bool(project["project_id"])),
            variant=project["variant"],
            source=project["source"],
            route_http_errors=False,
            report_api_status=False,
        )
        self._worker.result.connect(self._prepared)
        self._worker.exception.connect(self._failed)
        self._worker.start()

    @pyqtSlot(object)
    def _failed(self, error):
        if self.sender() is not self._worker:
            return
        self._bridge.disconnect()
        reason = str(error) if type(error) is ValueError else "请检查文档目录和本机数据目录的读写权限。"
        self._warn(f"无法准备 Codex 工作区。{reason}")

    @pyqtSlot(object)
    def _prepared(self, handoff: CodexLaunch):
        if self.sender() is self._worker and self._bridge.active:
            self._worker = None
            self._pending = handoff
            self._status_changed(self._bridge.status)

    def _status_changed(self, status: str):
        if not self._bridge.active:
            self._worker = self._pending = None
            self._clear_warning()
            if status.startswith(("连接失败", "已撤权")):
                self._warn(status)
            return
        if self._pending is None or status != "等待连接":
            return
        handoff, self._pending = self._pending, None
        if not QDesktopServices.openUrl(QUrl.fromEncoded(handoff.url.encode("ascii"))):
            self._warn(
                "无法打开 Codex。请检查是否已安装桌面客户端，或在 Codex 中打开以下目录，"
                "新建对话并发送下方消息。\n\n"
                f"{handoff.directory}\n\n{handoff.prompt}"
            )

    def _clear_warning(self):
        if self._warning is not None:
            self._warning.close()
            self._warning = None

    def _warn(self, message):
        box = QMessageBox(self.parent())
        box.setWindowTitle("在 Codex 中打开")
        box.setWindowModality(Qt.WindowModality.NonModal)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        box.setText(message)
        box.finished.connect(box.deleteLater)
        box.finished.connect(self._dismissed)
        self._warning = box
        box.show()

    def _dismissed(self):
        self._warning = None
