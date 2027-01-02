# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One live workbench view with independently revocable script sessions."""

from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QObject, Qt, pyqtSignal

from transbridge.application.workbench_api import Grant
from transbridge.sdk.protocol import WorkbenchError
from transbridge.sdk.window_readiness import WindowIssue
from transbridge.ui.workbench.external_control import Navigation, ResultView, StateReader, WindowPort

from .workbench_connection import WorkbenchConnection
from .workbench_dispatch import GuiDispatch

_MAX_AUTO_SESSIONS = 32
# A parked grant still owns its operation history. Bound retained state as well as live pipe workers.
_MAX_RETAINED = 128


class _Status(QObject):
    changed = pyqtSignal(str, str)


class WorkbenchBridge(QObject):
    status_changed = pyqtSignal(str)

    def __init__(
        self,
        ctx,
        step2,
        parent,
        *,
        dialogue=None,
        save_failed=lambda: False,
        transport_factory=None,
    ):
        super().__init__(parent)
        self._ctx = ctx
        self._state = StateReader(ctx, step2, dialogue=dialogue)
        self._navigation = Navigation(ctx, step2, self._state)
        self._results = ResultView(ctx, step2, self._state, self._navigation)
        self._dispatch = GuiDispatch(self)
        self._save_failed = save_failed
        self._factory = transport_factory
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="workbench-listener")
        self._changes = _Status()
        self._changes.changed.connect(self._receive_status, Qt.ConnectionType.QueuedConnection)
        self._closed = False
        self._status = "未连接"
        self._last_disconnected = None
        self._button = None
        self._connections = {}
        self._discovery = None

    def enable_discovery(self):
        """Install the production window endpoint. The workspace must be initialized to use it."""
        if self._closed or self._discovery is not None or self._factory is not None:
            return
        from .codex_launch import refresh_initialized_workspace
        from .workbench_discovery import WindowDiscovery

        self._worker.submit(refresh_initialized_workspace)
        self._discovery = WindowDiscovery(
            self._state,
            self._dispatch,
            self._worker,
            open_session=self._open_auto,
            retire=self._retire,
            control=self._control,
        )

    @property
    def active(self):
        """The launcher follows only the handoff initiated from its own button."""
        return self._button is not None

    @property
    def status(self):
        return self._status

    def _set_status(self, value):
        self._status = value
        self.status_changed.emit(self.status)

    def _receive_status(self, identifier, status):
        is_button = identifier == self._button
        if status.startswith("连接失败"):
            self._retire(identifier)
        if is_button or (not self.active and identifier == self._last_disconnected and status.startswith("已撤权")):
            self._set_status(status)

    def describe(self):
        return self._state.describe()

    def _check_ready(self):
        if self._closed or getattr(self.parent(), "close_pending", False):
            raise WorkbenchError("UNAVAILABLE", "工作台正在关闭。")
        if error := self.describe()["error"]:
            pending = error in (WindowIssue.PROJECT_LOADING, WindowIssue.VIEW_PENDING)
            raise WorkbenchError("UNAVAILABLE", error, retryable=pending)

    def start(self):
        self._check_ready()
        self.disconnect()
        grant, _ = self._open(button=True)
        self._set_status("正在准备连接" if self._factory is None else "等待连接")
        return grant.id

    def _reserve_listener(self, *, new):
        sessions = []
        for identifier, connection in tuple(self._connections.items()):
            if connection.slot is None:
                continue
            if connection.slot.retire():
                self._retire(identifier)
            else:
                sessions.append(connection)
        if new and len(sessions) >= _MAX_RETAINED:
            raise WorkbenchError("LIMIT_EXCEEDED", "当前窗口保留的会话记录已达到上限。")
        live = [connection for connection in sessions if not connection.slot.parked]
        if len(live) >= _MAX_AUTO_SESSIONS and not any(connection.park(self._worker) for connection in live):
            raise WorkbenchError("LIMIT_EXCEEDED", "当前窗口的连接均在使用中。", retryable=True)

    def _open_auto(self):
        self._check_ready()
        self._reserve_listener(new=True)
        return self._open(button=False)

    def _control(self, action, identifier):
        connection = self._connections.get(identifier)
        if connection is None or connection.slot is None:
            raise WorkbenchError("BINDING_EXPIRED", "会话不存在或已失效。")
        if action == "abandon":
            if not connection.slot.retire(failed=True):
                raise WorkbenchError("BUSY", "会话已在使用。")
            self._retire(identifier)
            return None
        if connection.slot.parked:
            self._reserve_listener(new=False)
        return connection.wake(self._worker)

    def _open(self, *, button):
        grant = Grant(self._state.binding(), self._state.freeze_selection(), window_bound=True)
        port = WindowPort(
            grant,
            ctx=self._ctx,
            state=self._state,
            navigation=self._navigation,
            results=self._results,
            dispatch=self._dispatch,
        )
        changes = self._changes

        def notify(status):
            changes.changed.emit(grant.id, status)

        connection = WorkbenchConnection(
            port,
            self.parent(),
            save_failed=self._save_failed,
            notify=notify,
            revoke=lambda: self._retire(grant.id),
            window_id=None if button else self._discovery.id,
        )
        self._connections[grant.id] = connection
        if button:
            self._button = grant.id
        try:
            return grant, connection.start(self._worker, self._factory)
        except Exception:
            self._retire(grant.id)
            raise

    def _retire(self, identifier):
        if (connection := self._connections.pop(identifier, None)) is None:
            return
        connection.close(self._worker, synchronous=self._factory is not None)
        if self._button == identifier:
            self._button = None
            self._last_disconnected = identifier
            self._set_status("已断开")

    def disconnect(self):
        if self.active:
            self._retire(self._button)

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self._discovery is not None:
            self._discovery.close()
        for identifier in tuple(self._connections):
            self._retire(identifier)
        self._worker.shutdown(wait=False)
