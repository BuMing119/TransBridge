# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal

from transbridge.application.contracts import JobRef
from transbridge.application.tasks import (
    OwnerRef,
    TaskCenterAction,
    TaskCenterActions,
    TaskCenterItem,
    TaskHistoryNavigationRegistry,
    TaskRecoveryIntentRegistry,
    TaskRetryContext,
    TaskRetryIntentRegistry,
    TaskRuntime,
)
from transbridge.ui.presentation.task_projection import TaskProjectionBinding

from .panel import TaskCenterPanel


class TaskCenterController(QObject):
    """Own one TaskRuntime subscription and marshal events onto the GUI thread."""

    activity_changed = pyqtSignal(object)
    navigation_requested = pyqtSignal(object)

    def __init__(self, runtime, runtime_context, panel: TaskCenterPanel, *, parent=None) -> None:
        super().__init__(parent)
        self._runtime = runtime
        self._context = runtime_context
        self._panel = panel
        metadata = dict(runtime_context.metadata)
        self._actor = OwnerRef(
            owner_id=runtime_context.owner_id,
            entrypoint=metadata.get("entrypoint", "gui"),
            project_id=getattr(runtime_context, "project_id", None),
            variant_id=getattr(runtime_context, "variant_id", None),
            session_id=getattr(runtime_context, "session_id", None),
            permissions=frozenset((*runtime_context.permissions, TaskRuntime.MANAGE_PERMISSION)),
        )
        context_ref = metadata.get("context_ref", "")
        context_fingerprint = metadata.get("context_fingerprint", "")
        self._retry_context = (
            TaskRetryContext(self._actor, context_ref, context_fingerprint)
            if context_ref and context_fingerprint
            else None
        )
        self._actions = self._resolve_actions(runtime.use_cases)
        self._binding = TaskProjectionBinding(runtime.tasks, self._actor, self.activity_changed.emit)
        self.activity_changed.connect(self._render_activity)
        panel.pause_requested.connect(lambda run_id, revision: self._control("pause", run_id, revision))
        panel.resume_requested.connect(lambda run_id, revision: self._control("resume", run_id, revision))
        panel.cancel_requested.connect(lambda run_id, revision: self._control("cancel", run_id, revision))
        panel.action_requested.connect(self._execute_action)

    def start(self) -> None:
        self._binding.start()
        self.refresh_catalogs()

    def refresh_catalogs(self) -> None:
        try:
            self._panel.render_history(
                self._actions.list_history(self._actor, retry_context=self._retry_context, limit=100)
            )
            self._panel.render_recovery(self._actions.list_recovery(self._actor))
        except Exception as exc:
            self._panel.show_error(f"任务目录读取失败：{exc}")

    def _render_activity(self, state) -> None:
        self._panel.render_activity(state)
        if state.is_terminal:
            self.refresh_catalogs()

    def close(self) -> None:
        self._binding.close()

    def _control(self, action: str, run_id: str, revision: int) -> None:
        states = {state.run_id: state for state in self._binding.states()}
        state = states.get(run_id)
        if state is None:
            self._panel.show_error("任务已不在当前活动目录中。")
            return
        ref = JobRef(state.job_id, state.owner.owner_id, state.run_id)
        try:
            projection = getattr(self._runtime, "task_projection", None)
            if projection is None:
                # Legacy shell test hosts have no request service; production AppRuntime
                # always supplies the shared application control projection.
                getattr(self._runtime.tasks, action)(ref, self._actor, expected_revision=revision)
            else:
                result = projection.control(ref, self._actor, action, expected_revision=revision)
                if not result.accepted:
                    self._panel.show_error(f"任务操作失败：{result.message}")
        except Exception as exc:
            self._panel.show_error(f"任务操作失败：{exc}")

    def _execute_action(self, selected, action: TaskCenterAction) -> None:
        if not isinstance(selected, TaskCenterItem):
            self._panel.show_error("当前活动尚未提供可验证的历史或恢复记录。")
            return
        error_message = ""
        try:
            result = self._actions.execute(
                selected,
                action,
                self._actor,
                retry_context=self._retry_context,
            )
            if result.navigation is not None:
                self.navigation_requested.emit(result.navigation)
        except Exception as exc:
            error_message = f"任务操作失败：{exc}"
        finally:
            self.refresh_catalogs()
        if error_message:
            self._panel.show_error(error_message)

    @staticmethod
    def _resolve_actions(use_cases) -> TaskCenterActions:
        if "task_center_actions" in use_cases.names():
            return use_cases.resolve("task_center_actions")
        return TaskCenterActions(
            use_cases.resolve("task_history"),
            use_cases.resolve("task_recovery"),
            TaskRetryIntentRegistry(),
            TaskRecoveryIntentRegistry(),
            TaskHistoryNavigationRegistry(),
        )
