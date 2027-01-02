# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Use the desktop business context with launch-bound dispatch and no chat or tool registry."""

from transbridge.smart_assistant.tools.types import ExecutionContext


class WorkbenchExecution(ExecutionContext):
    def __init__(self, app, request, dispatch, editable, cancellation):
        super().__init__(app_context=app, request_context=request, owner_id=request.owner_id)
        self.cancellation_token = cancellation
        self._dispatch = dispatch
        self._editable = editable

    def call_on_app_thread(self, app_ctx, fn, *, timeout=30.0):
        if app_ctx is not self.app_context:
            raise ValueError("工作台窗口不匹配。")
        return self._dispatch(fn)

    def safe_mutate(self, fn):
        self.safe_mutate_wait(fn)

    def require_editable(self, keys=None):
        self._dispatch(lambda: self._editable(keys))
