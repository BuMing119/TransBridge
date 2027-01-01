# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
ApiWorker: 通用后台工作线程。
所有 API 请求必须通过此类在后台线程执行，严禁在主线程直接调用 API。
"""

from collections.abc import Callable
from dataclasses import dataclass, field
import logging
from time import monotonic_ns

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QObject, QThread, pyqtSignal

from transbridge.application.ports.paratranz import ExternalServiceError

from .paratranz_feedback import rejected, service_feedback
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


@dataclass(frozen=True, repr=False)
class ParaTranzOperation:
    """A page operation tied to the credentials captured by its request."""

    config: object
    call: Callable
    on_unauthorized: Callable[[str], None] | None = None
    forbidden_hint: str = ""
    write_target: str = ""
    private_mail: bool = False
    recipient_id: int | None = None

    def __call__(self):
        return self.call()


class _HttpErrorBus(QObject):
    http_error = pyqtSignal(int, str)  # (status_code, error_message)
    paratranz_unauthorized = pyqtSignal(object)  # ParaTranzRequestConnection
    relogin_requested = pyqtSignal(object, object)  # AppContext, callback(config, user)
    inline_auth_changed = pyqtSignal(object)  # AppContext


_http_error_bus: _HttpErrorBus | None = None


def get_http_error_bus() -> _HttpErrorBus:
    """返回由 Qt 应用持有的 HTTP 错误信号总线单例。"""

    global _http_error_bus
    if _http_error_bus is None or sip.isdeleted(_http_error_bus):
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
    if _api_status_bus is None or sip.isdeleted(_api_status_bus):
        application = QCoreApplication.instance()
        if application is None:
            raise RuntimeError("API status bus requires an active Qt application")
        _api_status_bus = _ApiStatusBus(application)
    return _api_status_bus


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
    exception = pyqtSignal(object)
    authentication_failed = pyqtSignal(str)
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
        self._connection = None
        if route_http_errors and isinstance(fn, ParaTranzOperation):
            self._connection = ParaTranzRequestConnection.capture(fn.config)
            if fn.on_unauthorized is not None:
                self.authentication_failed.connect(fn.on_unauthorized)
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
        operation = self._fn if isinstance(self._fn, ParaTranzOperation) else None
        if self._api_status_bus is not None:
            self._api_status_bus.request_started.emit()
        try:
            self.result.emit(self._fn(*self._args, **self._kwargs))
            if operation and operation.private_mail and type(operation.recipient_id) is int:
                _logger.info("ParaTranz 私信 recipient=%d 已发送", operation.recipient_id)
            if self._api_status_bus is not None:
                self._api_status_bus.request_finished.emit(True)
        except Exception as exc:
            status = exc.status if isinstance(exc, ExternalServiceError) else None
            if operation and operation.private_mail:
                # Even exception causes, response IDs and headers may echo private messages.
                recipient = operation.recipient_id
                if type(recipient) is int:
                    _logger.warning(
                        "ParaTranz 私信 recipient=%d %s", recipient, "未发送" if rejected(exc) else "待核实"
                    )
            else:
                _logger.exception("ApiWorker 捕获异常")
            err_str = (
                service_feedback(exc, forbidden_hint=operation.forbidden_hint, write_target=operation.write_target)
                if operation
                else str(exc)
            )
            if self._connection is not None and status == 401:
                self.authentication_failed.emit("ParaTranz 登录已失效，请重新登录。")
                self._http_error_bus.paratranz_unauthorized.emit(self._connection)
                self._http_error_bus.http_error.emit(status, err_str)
            else:
                self.exception.emit(exc)
                self.error.emit(err_str)
            if self._api_status_bus is not None:
                self._api_status_bus.request_finished.emit(False)
