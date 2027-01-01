# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Route external requests to local review. There is no remote approval command."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
import logging

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import QMessageBox

from transbridge.application.workbench_api.history import reconcile, request_undo
from transbridge.application.workbench_api.proposals import build_proposals
from transbridge.persistence.workbench_operations import OperationStore
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.coordinators.workbench_dispatch import GuiDispatch

from .commit import WorkbenchCommit
from .edit_flow_review import ReviewQueue
from .operation_history import OperationHistory

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Authorization:
    grant: str
    check: Callable[[], None]
    binding: object


class _Delivery(QObject):
    """Outlive the window while an already-started command records its outcome."""

    finished = pyqtSignal(object, object)


class EditFlow(QObject):
    pending_changed = pyqtSignal(int)

    def __init__(self, ctx, state_reader, navigation, parent, *, save_failed=lambda: False, store=None):
        super().__init__(parent)
        self._window = parent
        self._ctx = ctx
        self._commands = ctx.project_commands
        self._state = state_reader
        self._save_failed = save_failed
        self._store = store or OperationStore()
        self._dispatch = GuiDispatch(self)
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="external-review")
        self._delivery = _Delivery()
        self._delivery.finished.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self._closed = False
        self._grant: _Authorization | None = None
        self._history: OperationHistory | None = None
        self._detach = None
        self._reviews = ReviewQueue(
            parent,
            store=self._store,
            commit=self._commit,
            check_grant=self._check_grant,
            submit=self._submit,
            notify=self._notify,
            changed=self.pending_changed.emit,
            locate=navigation.focus,
        )

    @property
    def pending_count(self) -> int:
        return self._reviews.count

    def _notify(self, text):
        box = QMessageBox(self._window)
        box.setWindowTitle("外部操作")
        box.setWindowModality(Qt.WindowModality.NonModal)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        box.show()

    def _submit(self, task, done):
        delivery = self._delivery
        future = self._worker.submit(task)
        future.add_done_callback(lambda completed: delivery.finished.emit(done, completed))

    def _finish(self, done, future):
        result, error = None, None
        try:
            result = future.result()
        except WorkbenchError as exc:
            error = exc.message or exc.code
            if self._closed:
                _logger.warning("External review closed with an unresolved operation (%s)", exc.code)
        except Exception as exc:
            # Raw exceptions can include the original translation or an entry key.
            _logger.error("External review failed (%s)", type(exc).__name__)
            error = "无法处理外部操作，请在本机操作历史中核对结果。"
        if not self._closed:
            done(result, error)

    def _check_open(self):
        if self._closed:
            raise WorkbenchError("BINDING_EXPIRED", "工作台已关闭。")

    def _check_grant(self, grant_id):
        """May run inside the project lifecycle lock. Never read Qt or storage here."""
        self._check_open()
        grant = self._grant
        if grant is None or grant.grant != grant_id:
            raise WorkbenchError("BINDING_EXPIRED", "外部操作授权已失效。")
        grant.check()

    def _identity(self):
        binding = self._state.binding()
        if not binding.available:
            raise WorkbenchError("BINDING_EXPIRED", "请在原工程、翻译版本及来源中核对操作。")
        return binding.project_id, binding.variant_id, binding.source_id

    def _bind(self, grant_id, check):
        self._check_open()
        check()
        identity = self._identity()
        binding = self._state.binding()
        if self._grant is not None and (self._grant.grant != grant_id or self._grant.binding != binding):
            raise WorkbenchError("BINDING_EXPIRED", "请在原工作台重新连接。")
        self._grant = _Authorization(grant_id, check, binding)
        return identity

    def _commit(self, grant_id=None, *, binding=None):
        check = self._check_open if grant_id is None else partial(self._check_grant, grant_id)

        def on_ui(callback):
            def guarded():
                expected = binding if grant_id is None else self._grant.binding
                if self._state.binding() != expected:
                    raise WorkbenchError("BINDING_EXPIRED", "工程、版本或来源已切换，请重新核对。")
                return callback()

            return self._dispatch.call(guarded, check)

        return WorkbenchCommit(self._ctx, self._state, on_ui=on_ui)

    def propose(self, grant_id, operation_id, before, params, check, request_check=None):
        """Called only by an IPC worker. Serialize retries with local decisions."""
        return self._run(grant_id, operation_id, "translation.propose", params, check, request_check or check, before)

    def command(self, grant_id, operation_id, method, params, check, request_check=None):
        if method not in {"history.status", "history.cancel", "history.request_undo"}:
            raise WorkbenchError("UNKNOWN_METHOD", "脚本只能查询、取消或请求撤销本次授权的操作。")
        return self._run(grant_id, operation_id, method, params, check, request_check or check, None)

    def _run(self, grant_id, operation_id, method, params, check, request_check, before):
        self._check_open()
        if QThread.currentThread() == self.thread():
            raise WorkbenchError("UNAVAILABLE", "外部操作必须从后台连接发起。")
        try:
            future = self._worker.submit(
                self._process, grant_id, operation_id, method, params, check, request_check, before
            )
        except RuntimeError as exc:
            raise WorkbenchError("BINDING_EXPIRED", "原工作台已关闭。") from exc
        record = future.result()
        request_check()
        return record.public()

    def _process(self, grant_id, operation_id, method, params, check, request_check, before):
        identity = self._dispatch.call(partial(self._bind, grant_id, check), request_check)
        request = {"method": method, **params}
        if operation_id:
            # Retry matching precedes looking up a now-expired read scope.
            replay = self._store.replay(grant_id, operation_id, request)
            if replay is not None:
                if replay.status == "awaiting_review" and not replay.undo_of:
                    self._dispatch.call(partial(self._reviews.enqueue, replay), check)
                return self._status(replay, request_check)
        request_check()
        if method == "translation.propose":
            proposals = build_proposals(before, params["changes"])
            request_check()
            record, _ = self._store.register(
                grant_id=grant_id,
                operation_id=operation_id,
                project_id=identity[0],
                variant_id=identity[1],
                source=identity[2],
                request=request,
                proposals=proposals,
                check=request_check,
            )
            if record.status == "awaiting_review":
                self._dispatch.call(partial(self._reviews.enqueue, record), check)
            return record
        if method == "history.cancel":
            record = self._store.cancel(grant_id, operation_id, params["id"], request, check=request_check)
            self._dispatch.call(partial(self._reviews.remove, (grant_id, record.operation_id)), check)
            return record
        record = self._store.get(grant_id, params["id"])
        if record is None or (record.project_id, record.variant_id, record.source) != identity:
            raise WorkbenchError("OPERATION_NOT_FOUND", "本次授权下找不到目标操作。")
        record = self._status(record, request_check)
        if method == "history.request_undo":
            request_check()
            record = request_undo(self._store, grant_id, operation_id, record, check=request_check)
            self._dispatch.call(partial(self._offer_undo, record), request_check)
        return record

    def _offer_undo(self, record):
        # A pending undo remains visible in local history without stealing a draft's focus.
        if not self._state.editing():
            self._history_window().request_undo(record, partial(self._check_grant, record.grant_id))

    def _status(self, record, check):
        failed = self._dispatch.call(self._save_failed, check)
        return reconcile(self._store, self._commands, record, save_failed=failed)

    def review(self):
        self._reviews.open()

    def history(self):
        try:
            window = self._history_window()
        except WorkbenchError as exc:
            self._notify(exc.message)
            return
        window.show()
        window.raise_()
        window.activateWindow()

    def _history_window(self):
        self._identity()
        if self._history is None:
            self._history = OperationHistory(
                self._window,
                store=self._store,
                commands=self._commands,
                commit=self._commit(binding=self._state.binding()),
                identity=self._identity,
                binding=self._state.binding,
                save_failed=self._save_failed,
                check_grant=self._check_grant,
            )
            self._detach = self._state.observe(self._close_history)
        return self._history

    def _close_history(self):
        if self._history is not None:
            self._detach()
            self._history.close()
            self._history.deleteLater()
            self._history = self._detach = None

    def revoke(self, grant_id):
        if self._grant is None or self._grant.grant != grant_id:
            return
        self._grant = None
        self._reviews.revoke(grant_id)
        self._submit(partial(self._store.revoke, grant_id), lambda _, error: error and self._notify(error))

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self._grant is not None:
            self.revoke(self._grant.grant)
        self._close_history()
        # Revocation must reach the journal even if the main window is already gone.
        self._worker.shutdown(wait=False)
