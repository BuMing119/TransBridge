# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Own the lifetime of an optional, explicitly authorized local connection per window."""

from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal

from transbridge.application.workbench_api import Grant, WorkbenchSession
from transbridge.application.workbench_api.scopes import GRANT_SECONDS, MAX_CAPTURED_KEYS
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.project_rows import ProjectRowsCollection
from transbridge.ui.workbench.external_control import Navigation, ResultView, StateReader, WindowPort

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
        allow_edits=False,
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
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._expire)
        self._closed = False
        self._status = "未连接"
        self._last_disconnected = None
        self._session = None
        self._transport = None
        self._detach = None
        self._edits = None
        if allow_edits:
            from transbridge.ui.workbench.external_control.edit_flow import EditFlow

            self._edits = EditFlow(ctx, self._state, self._navigation, parent, save_failed=save_failed)
            self._edits.pending_changed.connect(self._pending_changed)

    @property
    def active(self):
        return self._session is not None

    @property
    def edits_enabled(self):
        return self._edits is not None

    @property
    def status(self):
        count = self._edits.pending_count if self._edits else 0
        return f"{self._status} · 待审 {count} 批" if count else self._status

    def _pending_changed(self, _count):
        self.status_changed.emit(self.status)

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
        return {**self._state.describe(), "binding": (self._state.binding(), self._state.view_revision())}

    def start(self, *, scope="selection", control=False, references=False, propose=False):
        if self._closed or self.active:
            raise WorkbenchError("UNAVAILABLE", "请在可用工作台断开原授权后重试。")
        if scope not in ("selection", "filtered", "source") or (propose and self._edits is None):
            raise WorkbenchError("SCOPE_DENIED", "未启用此共享范围或送审功能。")
        if error := self.describe()["error"]:
            raise WorkbenchError("UNAVAILABLE", error)
        selection = self._state.freeze_selection()
        filtered = self._state.freeze_filtered() if scope == "filtered" else None
        if len(selection) > MAX_CAPTURED_KEYS or (filtered is not None and len(filtered) > MAX_CAPTURED_KEYS):
            raise WorkbenchError("LIMIT_EXCEEDED", "请缩小本次共享的选区或筛选范围。")
        grant = Grant(
            self._state.binding(),
            scope,
            selection,
            filtered,
            control=control,
            references=references,
            propose=propose,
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

        self._session = WorkbenchSession(grant, port, self._edits, notify)
        self._detach = self._state.observe(self.disconnect)
        self._timer.start(GRANT_SECONDS * 1000)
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

    def _expire(self):
        self.disconnect()
        self._set_status("授权已到期，请重新连接。")

    def disconnect(self):
        if not self.active:
            return
        session, self._session = self._session, None
        self._last_disconnected = session.grant.id
        session.close()
        self._timer.stop()
        self._detach()
        self._detach = None
        self._results.disown()
        if self._edits:
            self._edits.revoke(session.grant.id)
        if self._factory is None:
            self._worker.submit(self._transport.close)
        else:
            self._transport.close()
        self._transport = None
        self._set_status("已断开")

    def review(self):
        if self._edits:
            self._edits.review()

    def history(self):
        if self._edits:
            self._edits.history()

    def close(self):
        if self._closed:
            return
        self._closed = True
        self.disconnect()
        if self._edits:
            self._edits.close()
        self._worker.shutdown(wait=False)
