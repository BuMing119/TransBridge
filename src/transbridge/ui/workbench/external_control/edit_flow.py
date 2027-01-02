# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Execute a script's edit or undo against the window that launched it."""

from concurrent.futures import ThreadPoolExecutor
from functools import partial
import logging

from PyQt6.QtCore import QObject, QThread

from transbridge.application.workbench_api.history import apply_changes, reconcile, undo
from transbridge.persistence.workbench_operations import OperationStore
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.coordinators.workbench_dispatch import GuiDispatch

from .commit import WorkbenchCommit
from .state_reader import WindowBinding

_logger = logging.getLogger(__name__)


class EditFlow(QObject):
    def __init__(self, ctx, state_reader, parent, *, save_failed=lambda: False, store=None):
        super().__init__(parent)
        self._ctx = ctx
        self._commands = ctx.project_commands
        self._state = state_reader
        self._save_failed = save_failed
        self._store = store or OperationStore()
        self._dispatch = GuiDispatch(self)
        # A committed edit must finish recording its receipt even if the IPC thread exits.
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="workbench-edits")
        self._closed = False
        self._grant: tuple[str, WindowBinding] | None = None
        self._last_source_grant = None

    def _bind(self, grant_id):
        binding = self._state.binding()
        if self._closed:
            raise WorkbenchError("BINDING_EXPIRED", "工作台已关闭。")
        if not binding.available:
            raise WorkbenchError("UNAVAILABLE", "当前工程视图不可用。")
        if self._grant is None:
            self._grant = (grant_id, binding)
        elif self._grant != (grant_id, binding):
            raise WorkbenchError("TARGET_CHANGED", "当前工作台目标与操作目标不一致。")
        return self._grant

    def apply(self, grant_id, operation_id, before, params, check, *, request_check=None):
        return self._run(grant_id, operation_id, "translation.apply", params, check, request_check, before)

    def command(self, grant_id, operation_id, method, params, check, *, request_check=None):
        if method not in {"history.status", "history.cancel", "history.undo"}:
            raise WorkbenchError("UNKNOWN_METHOD", "不支持该工作台操作。")
        return self._run(grant_id, operation_id, method, params, check, request_check, None)

    def _run(self, grant_id, operation_id, method, params, check, request_check, before):
        if self._closed:
            raise WorkbenchError("BINDING_EXPIRED", "工作台已关闭。")
        if QThread.currentThread() == self.thread():
            raise WorkbenchError("UNAVAILABLE", "外部操作必须从后台连接发起。")

        def validate():
            check()
            if request_check is not None:
                request_check()

        grant = self._dispatch.call(partial(self._bind, grant_id), validate)

        def guard():
            # Also runs under the project lifecycle lock. Never read Qt or storage here.
            if self._closed:
                raise WorkbenchError("BINDING_EXPIRED", "工作台连接已失效。")
            if self._grant is not grant:
                check()
                raise WorkbenchError("TARGET_CHANGED", "工作台目标已变化。")
            validate()

        try:
            future = self._worker.submit(self._process, grant, operation_id, method, params, guard, before)
        except RuntimeError as exc:
            raise WorkbenchError("BINDING_EXPIRED", "原工作台已关闭。") from exc
        record = future.result()
        guard()
        return record.public()

    def _process(self, grant, operation_id, method, params, check, before):
        check()
        grant_id, binding = grant

        def on_ui(callback):
            def guarded():
                if self._state.binding() != binding:
                    raise WorkbenchError("TARGET_CHANGED", "工程、翻译版本或来源已切换。")
                return callback()

            return self._dispatch.call(guarded, check)

        request = {"method": method, **params}
        record = self._store.replay(grant_id, operation_id, request) if operation_id else None
        commit = WorkbenchCommit(self._ctx, self._state, on_ui=on_ui)
        if record is None and method == "translation.apply":
            return apply_changes(
                self._store,
                commit,
                grant_id=grant_id,
                operation_id=operation_id,
                project_id=binding.project_id,
                variant_id=binding.variant_id,
                source=binding.source_id,
                request=request,
                before=before,
                check=check,
            )
        replay = record is not None
        if not replay:
            record = self._store.get(grant_id, params["id"])
        if record is None or (record.project_id, record.variant_id, record.source) != (
            binding.project_id,
            binding.variant_id,
            binding.source_id,
        ):
            raise WorkbenchError("OPERATION_NOT_FOUND", "本次连接下找不到目标操作。")
        if method == "history.cancel":
            raise WorkbenchError("OPERATION_CONFLICT", "译文修改不支持取消。")
        if "start_request_id" in params and record.status == "committing":
            # A staged command without a recorded receipt has no undo evidence.
            # A read-only recovery must not turn it into a confirmed success.
            raise WorkbenchError("RECEIPT_PENDING", "提交回执尚未登记。")
        record = reconcile(self._store, self._commands, record, save_failed=on_ui(self._save_failed))
        if not replay and method == "history.undo":
            return undo(self._store, commit, record, grant_id=grant_id, operation_id=operation_id, check=check)
        return record

    def _record_revocation(self, grant_id):
        try:
            self._store.revoke(grant_id)
        except Exception as exc:
            # The live grant has already been invalidated. Avoid logging project data.
            _logger.error("Could not record workbench disconnection (%s)", type(exc).__name__)

    def revoke(self, grant_id):
        if self._last_source_grant != grant_id and (self._grant is None or self._grant[0] != grant_id):
            return
        self._last_source_grant = None
        self._grant = None
        self._worker.submit(self._record_revocation, grant_id)

    def release_source(self, grant_id):
        """Invalidate in-flight commits. Keep source-qualified receipts until the launch ends."""
        if self._grant is not None and self._grant[0] == grant_id:
            self._last_source_grant = grant_id
            self._grant = None

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self._grant is not None:
            self.revoke(self._grant[0])
        elif self._last_source_grant is not None:
            self.revoke(self._last_source_grant)
        self._worker.shutdown(wait=False)
