# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
ApiWorker: 通用后台工作线程。
所有 API 请求必须通过此类在后台线程执行，严禁在主线程直接调用 API。
"""

from collections.abc import Callable
from dataclasses import dataclass, field
import logging
import re
from time import monotonic_ns
import traceback

from PyQt6.QtCore import QCoreApplication, QObject, QThread, pyqtSignal

from .worker_registry import get_api_worker_registry

_logger = logging.getLogger(__name__)


# ── 全局 HTTP 错误信号总线 ──────────────────────────────────────────────────


@dataclass(frozen=True, repr=False)
class ParaTranzRequestConnection:
    """Only the connection that produced a 401 may request authentication."""

    config: object
    endpoint: str
    token: str
    account: int | None
    started: int = field(default_factory=monotonic_ns)

    @classmethod
    def capture(cls, config):
        return cls(config, getattr(config, "base_url", ""), config.token, getattr(config, "user_id", None))

    def matches(self, config) -> bool:
        return (
            config is self.config
            and self.endpoint == getattr(config, "base_url", "")
            and self.token == config.token
            and (self.account is None or self.account == getattr(config, "user_id", None))
        )


class _HttpErrorBus(QObject):
    """
    模块级信号总线，用于将 401/403 HTTP 错误路由到 MainWindow 统一处理。

    Qt 信号跨线程安全（AutoConnection 机制），无需额外加锁。
    """

    http_error = pyqtSignal(int, str)  # (status_code, error_message)


_http_error_bus: _HttpErrorBus | None = None


def get_http_error_bus() -> _HttpErrorBus:
    """返回由 Qt 应用持有的 HTTP 错误信号总线单例。"""

    global _http_error_bus
    if _http_error_bus is None:
        application = QCoreApplication.instance()
        if application is None:
            raise RuntimeError("HTTP error bus requires an active Qt application")
        _http_error_bus = _HttpErrorBus(application)
    return _http_error_bus


# ── 全局 API 状态信号总线 ──────────────────────────────────────────────────


class _ApiStatusBus(QObject):
    """
    模块级信号总线，追踪所有 ApiWorker 的请求生命周期。
    供 MainWindow 状态栏 API 状态指示器使用。

    Qt 信号跨线程安全（AutoConnection 机制），无需额外加锁。
    """

    request_started = pyqtSignal()
    request_finished = pyqtSignal(bool)  # True=成功, False=失败


_api_status_bus: _ApiStatusBus | None = None


def get_api_status_bus() -> _ApiStatusBus:
    """返回由 Qt 应用持有的 API 状态信号总线单例。"""

    global _api_status_bus
    if _api_status_bus is None:
        application = QCoreApplication.instance()
        if application is None:
            raise RuntimeError("API status bus requires an active Qt application")
        _api_status_bus = _ApiStatusBus(application)
    return _api_status_bus


def _parse_http_status(error_str: str) -> int | None:
    """从 'API Error 401: ...' 格式的错误字符串中提取 HTTP 状态码。"""
    m = re.match(r"API Error (\d{3}):", error_str)
    return int(m.group(1)) if m else None


# 由信号总线集中处理的状态码；这些错误不再 emit error 信号（防止标签页重复弹窗）
_GLOBAL_HANDLE_STATUSES = {401, 403}


# ── ApiWorker ──────────────────────────────────────────────────────────────


class ApiWorker(QThread):
    """
    在后台线程中执行任意可调用对象，通过信号将结果或错误返回主线程。

    用法::

        def _fetch():
            return api.list_projects()

        worker = ApiWorker(_fetch)
        worker.result.connect(self._on_projects_loaded)
        worker.error.connect(self._on_error)
        worker.finished.connect(lambda: self._set_loading(False))
        worker.start()
        self._workers.append(worker)   # 保留引用，防止 GC
    """

    result = pyqtSignal(object)
    error = pyqtSignal(str)
    progress = pyqtSignal(int, int, str)  # current, total, message

    def __init__(
        self,
        fn: Callable,
        *args,
        route_http_errors: bool = True,
        report_api_status: bool = True,
        cancel_read_on_close: Callable[[], None] | None = None,
        **kwargs,
    ):
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self._route_http_errors = route_http_errors
        self._cancel_read_on_close = cancel_read_on_close
        # Resolve both buses on the owning GUI thread.  Module-level QObjects
        # created before QApplication are destroyed too late during interpreter
        # shutdown and can leave SIP wrapping an already torn-down Qt object.
        self._api_status_bus = get_api_status_bus() if report_api_status else None
        self._http_error_bus = get_http_error_bus()
        self._registry = get_api_worker_registry()

    def start(self, priority=QThread.Priority.InheritPriority) -> None:
        self._registry.retain(self, cancel_read_on_close=self._cancel_read_on_close)
        try:
            super().start(priority)
        except Exception:
            self._registry.release(self)
            raise

    def make_progress_callback(self):
        """返回一个可在工作线程中调用的进度回调，安全地 emit progress 信号。"""

        def _cb(current: int, total: int, msg: str = ""):
            self.progress.emit(current, total, msg)

        return _cb

    def run(self) -> None:
        if self._api_status_bus is not None:
            self._api_status_bus.request_started.emit()
        try:
            self.result.emit(self._fn(*self._args, **self._kwargs))
            if self._api_status_bus is not None:
                self._api_status_bus.request_finished.emit(True)
        except Exception as exc:
            err_str = str(exc)
            # 记录完整错误到日志
            _logger.error("ApiWorker 捕获异常:\n%s", traceback.format_exc())
            status = _parse_http_status(err_str)
            if self._route_http_errors and status in _GLOBAL_HANDLE_STATUSES:
                # 路由到全局信号总线，不再 emit error，防止标签页弹出重复 QMessageBox
                self._http_error_bus.http_error.emit(status, err_str)
            else:
                self.error.emit(err_str)
            if self._api_status_bus is not None:
                self._api_status_bus.request_finished.emit(False)
