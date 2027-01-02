# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Coordinate dictionary commands from the desktop menu and command palette."""

import logging
from threading import Event

from PyQt6 import sip
from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import QDialog, QMessageBox, QWidget

from transbridge.application.tasks.controls import CancellationToken
from transbridge.desktop_actions.execution.dictionary_application import apply_dictionary, save_dictionary
from transbridge.desktop_actions.execution.types import DesktopResult, ExecutionContext
from transbridge.ui.workers import ApiWorker

_logger = logging.getLogger(__name__)


class DictionaryCommands(QObject):
    busy_changed = pyqtSignal()

    def __init__(self, host):
        super().__init__()
        self._host = host
        self._worker: ApiWorker | None = None
        self._batch_dialog: QDialog | None = None
        self._cancel = Event()
        self._closed = False

    @property
    def busy(self) -> bool:
        return self._worker is not None or self._batch_dialog is not None

    def save(self) -> None:
        self._start(save_dictionary, selected_only=False)

    def save_batch(self) -> None:
        if self._closed or self.busy:
            return
        from transbridge.ui.dictionary_batch import BatchDictionaryDialog

        try:
            dialog = BatchDictionaryDialog(self._host.context, parent=self._dialog_parent())
        except (OSError, RuntimeError, ValueError):
            _logger.exception("Could not open batch dictionary import")
            QMessageBox.warning(self._dialog_parent(), "批量存入词典", "无法读取词典设置。请检查词典目录和语言设置。")
            return

        self._batch_dialog = dialog
        self.busy_changed.emit()
        try:
            dialog.exec()
            if not self._closed and dialog.changed:
                self._host.tool_windows.refresh_open_dictionary()
        finally:
            self._batch_dialog = None
            if not sip.isdeleted(dialog):
                dialog.deleteLater()
            if not self._closed:
                self.busy_changed.emit()

    def apply(self) -> None:
        self._start(apply_dictionary)

    def _dialog_parent(self) -> QWidget | None:
        return self._host if isinstance(self._host, QWidget) else None

    def _start(self, operation, **kwargs) -> None:
        if self._closed or self.busy or self._host.context.collection is None:
            return
        try:
            # Bind the click to this source before yielding to the worker.
            execution = ExecutionContext(app_context=self._host.context)
            self._cancel = Event()
            execution.cancellation_token = CancellationToken(self._cancel)
            worker = ApiWorker(
                operation,
                execution,
                **kwargs,
                route_http_errors=False,
                report_api_status=False,
                cancel_read_on_close=self._cancel.set,
            )
            self._worker = worker
            worker.result.connect(self._result)
            worker.error.connect(self._error)
            worker.finished.connect(self._finished)
            worker.finished.connect(worker.deleteLater)
            worker.start()
        except Exception:
            _logger.exception("无法启动词典操作")
            if self._worker is not None:
                self._worker.deleteLater()
                self._worker = None
            if not self._closed:
                QMessageBox.warning(self._dialog_parent(), "翻译词典", "无法启动词典操作，请检查当前工程和词典设置。")
        self.busy_changed.emit()

    @pyqtSlot(object)
    def _result(self, result: DesktopResult) -> None:
        if self._closed or self._cancel.is_set():
            return
        for warning in result.warnings or ():
            _logger.warning("%s", warning)
        if not result.success:
            self._error(result.message)
            return
        if "saved" in result.data:
            saved = result.data["saved"]
            if saved:
                self._host.tool_windows.refresh_open_dictionary()
                message = f"已将 {saved} 条译文存入个人库。"
            else:
                message = "没有新增或变更的可入库词条（仅收录已翻译、已检查或已审校词条）。"
            title = "存入词典"
        else:
            applied = result.data.get("applied", 0)
            key_hits = result.data.get("key_hits", 0)
            text_hits = result.data.get("text_hits", 0)
            misses = result.data.get("misses", 0)
            if applied:
                message = (
                    f"已从词典填入 {applied} 条译文：\n"
                    f"• 精确匹配：{key_hits} 条（标记为「已翻译」）\n"
                    f"• 文本匹配：{text_hits} 条（标记为「有疑问」）\n"
                    f"• 未命中：{misses} 条"
                )
            else:
                message = f"词典未命中可填入的空白词条（未命中 {misses} 条）。"
            title = "套用词典"
        QMessageBox.information(self._dialog_parent(), title, message)

    @pyqtSlot(str)
    def _error(self, error_message: str) -> None:
        if self._closed or self._cancel.is_set():
            return
        _logger.warning("词典操作异常：%s", error_message)
        QMessageBox.warning(
            self._dialog_parent(),
            "翻译词典操作失败",
            "未能完成词典操作。请先核对当前译文和词典内容，并检查翻译词典设置。",
        )

    @pyqtSlot()
    def _finished(self) -> None:
        self._worker = None
        self.busy_changed.emit()

    def close(self) -> None:
        self._closed = True
        self._cancel.set()
        if self._batch_dialog is not None and not sip.isdeleted(self._batch_dialog):
            self._batch_dialog.reject()
