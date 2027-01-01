# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Keep a single Codex session bound to the source open in this window."""

from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QObject, Qt, pyqtSignal

from transbridge.application.workbench_api import Grant, WorkbenchSession
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.project_rows import ProjectRowsCollection
from transbridge.ui.workbench.external_control import Navigation, ResultView, StateReader, WindowPort
from transbridge.ui.workbench.external_control.edit_flow import EditFlow

from .workbench_dispatch import GuiDispatch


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
        self._factory = transport_factory
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="workbench-listener")
        self._changes = _Status()
        self._changes.changed.connect(self._receive_status, Qt.ConnectionType.QueuedConnection)
        self._closed = False
        self._status = "未连接"
        self._last_disconnected = None
        self._session = None
        self._transport = None
        self._detach = None
        self._edits = EditFlow(ctx, self._state, parent, save_failed=save_failed)

    @property
    def active(self):
        return self._session is not None

    @property
    def status(self):
        return self._status

    def _set_status(self, value):
        self._status = value
        self.status_changed.emit(self.status)

    def _receive_status(self, identifier, status):
        if not self.active:
            if not self._closed and identifier == self._last_disconnected and status.startswith("已撤权"):
                self._set_status(status)
            return
        if self._session.grant.id != identifier:
            return
        if status.startswith("连接失败"):
            self.disconnect()
        self._set_status(status)

    def describe(self):
        return self._state.describe()

    def start(self):
        if self._closed:
            raise WorkbenchError("UNAVAILABLE", "工作台已关闭，请重新打开工程。")
        if error := self.describe()["error"]:
            raise WorkbenchError("UNAVAILABLE", error)
        self.disconnect()
        grant = Grant(
            self._state.binding(),
            self._state.freeze_selection(),
            result_view=isinstance(self._ctx.collection, ProjectRowsCollection),
        )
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

        self._session = WorkbenchSession(grant, port, self._edits, notify, tasks=getattr(self._ctx, "mod_tasks", None))
        self._detach = self._state.observe(self.disconnect)
        if self._factory is None:
            from transbridge.infra.workbench_ipc.listener import Listener

            self._transport = Listener(self._session, notify)
            self._worker.submit(self._transport.start)
            self._set_status("正在准备连接")
        else:
            session = self._session
            self._transport = self._factory(grant.id, session.handle, session.connected, session.disconnected)
            self._transport.start()
            self._set_status("等待连接")
        return grant.id

    def disconnect(self):
        if not self.active:
            return
        session, self._session = self._session, None
        self._last_disconnected = session.grant.id
        session.close()
        self._detach()
        self._detach = None
        self._results.disown()
        self._edits.revoke(session.grant.id)
        if (tasks := getattr(self._ctx, "mod_tasks", None)) is not None:
            tasks.revoke(session.grant.id)
        if self._factory is None:
            self._worker.submit(self._transport.close)
        else:
            self._transport.close()
        self._transport = None
        self._set_status("已断开")

    def close(self):
        if self._closed:
            return
        self._closed = True
        self.disconnect()
        self._edits.close()
        self._worker.shutdown(wait=False)
