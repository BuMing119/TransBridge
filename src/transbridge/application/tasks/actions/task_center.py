# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from ..activity import TaskActionAvailability, TaskNavigationIntent
from ..history import TaskHistoryPort, TaskHistoryRecord
from ..models import OwnerRef
from ..recovery import RecoveryCatalog, TaskRecoveryAvailability
from ..retry import TaskRetryContext, TaskRetryIntentRegistry
from .contracts import TaskCenterAction, TaskCenterActionError, TaskCenterActionResult, TaskCenterItem
from .navigation import TaskHistoryNavigationRegistry
from .recovery import TaskRecoveryIntentRegistry


class TaskCenterActions:
    """Projects and executes only actions proven by registered feature handlers."""

    def __init__(
        self,
        history: TaskHistoryPort,
        recovery: RecoveryCatalog,
        retry_intents: TaskRetryIntentRegistry,
        recovery_intents: TaskRecoveryIntentRegistry,
        navigators: TaskHistoryNavigationRegistry,
    ) -> None:
        self._history = history
        self._recovery = recovery
        self._retry_intents = retry_intents
        self._recovery_intents = recovery_intents
        self._navigators = navigators
        self._request_preflight = None

    def set_request_preflight(self, callback) -> None:
        """Apply mandatory ownership checks to the registries this facade actually uses."""
        self._retry_intents.set_request_preflight(callback)
        self._recovery_intents.set_request_preflight(callback)
        self._request_preflight = callback

    def list_history(
        self,
        actor: OwnerRef,
        *,
        retry_context: TaskRetryContext | None,
        limit: int = 100,
    ) -> tuple[TaskCenterItem, ...]:
        return tuple(
            self._history_item(record, actor, retry_context) for record in self._history.list(actor, limit=limit)
        )

    def list_recovery(self, actor: OwnerRef) -> tuple[TaskCenterItem, ...]:
        return tuple(self._recovery_item(candidate) for candidate in self._recovery.list(actor))

    def execute(
        self,
        item: TaskCenterItem,
        action: TaskCenterAction,
        actor: OwnerRef,
        *,
        retry_context: TaskRetryContext | None,
    ) -> TaskCenterActionResult:
        if action is TaskCenterAction.RECOVER:
            if item.source != "recovery":
                raise TaskCenterActionError("action_source_mismatch", "恢复操作只能用于恢复目录记录。")
            candidate = self._find_recovery(item, actor)
            if not self._recovery_item(candidate).available_actions.recover:
                raise TaskCenterActionError("action_unavailable", "此检查点已不可恢复，请刷新任务目录。")
            return TaskCenterActionResult(job_ref=self._recovery_intents.recover(candidate, actor))

        if item.source != "history":
            raise TaskCenterActionError("action_source_mismatch", "此操作只能用于不可变历史记录。")
        record = self._find_history(item, actor)
        projected = self._history_item(record, actor, retry_context)
        if action is TaskCenterAction.RETRY:
            if projected.retry_requires_preparation:
                if self._request_preflight is not None:
                    self._request_preflight(record.run_id, record.owner, actor)
                intent = self._navigators.prepare_retry(record, actor)
                if intent is None:
                    raise TaskCenterActionError("action_unavailable", "当前任务已不能重新准备，请刷新目录。")
                return TaskCenterActionResult(navigation=intent)
            if not projected.available_actions.retry or retry_context is None:
                raise TaskCenterActionError("action_unavailable", projected.reason_message or "此任务当前不可重试。")
            return TaskCenterActionResult(job_ref=self._retry_intents.retry(record, retry_context))
        if action in {TaskCenterAction.OPEN_RESULT, TaskCenterAction.OPEN_LOG}:
            intent = self._navigators.resolve(record, actor, action)
            if intent is None:
                raise TaskCenterActionError("navigation_unavailable", "结果或日志已不可用，请刷新任务目录。")
            return TaskCenterActionResult(navigation=intent)
        raise TaskCenterActionError("action_unknown", f"未知任务操作：{action}")

    def _history_item(
        self,
        record: TaskHistoryRecord,
        actor: OwnerRef,
        retry_context: TaskRetryContext | None,
    ) -> TaskCenterItem:
        result, result_reason = self._navigation_availability(record, actor, TaskCenterAction.OPEN_RESULT)
        log, log_reason = self._navigation_availability(record, actor, TaskCenterAction.OPEN_LOG)
        retry = retry_context is not None and self._retry_intents.supports(record.job_type)
        preparation = None
        preparation_reason = ""
        if not retry:
            try:
                preparation = self._navigators.prepare_retry(record, actor)
            except Exception as exc:
                preparation_reason = f"重新准备入口检查失败：{exc}"
        actions = TaskActionAvailability(
            retry=retry or preparation is not None, open_result=result is not None, open_log=log is not None
        )
        reason = (
            "重新准备会打开当前内容的配置窗口，请重新核对范围、预检并确认；不会自动重放旧任务。" if preparation else ""
        )
        if not any((actions.retry, actions.open_result, actions.open_log)):
            navigation_reason = result_reason or log_reason or preparation_reason
            if navigation_reason:
                reason = navigation_reason
            elif self._retry_intents.supports(record.job_type) and retry_context is None:
                reason = "当前上下文缺少安全重试所需的输入标识，且没有可用的结果或日志入口。"
            else:
                reason = "此历史记录没有已注册且当前可用的重试、结果或日志操作。"
        return TaskCenterItem(
            source="history",
            key=record.run_id,
            run_id=record.run_id,
            display_name=record.display_name,
            state_label=record.state.value,
            revision=record.terminal_revision,
            available_actions=actions,
            reason_message=reason,
            retry_requires_preparation=preparation is not None,
        )

    def _navigation_availability(
        self,
        record: TaskHistoryRecord,
        actor: OwnerRef,
        action: TaskCenterAction,
    ) -> tuple[TaskNavigationIntent | None, str]:
        try:
            return self._navigators.resolve(record, actor, action), ""
        except Exception as exc:
            label = "结果" if action is TaskCenterAction.OPEN_RESULT else "日志"
            return None, f"{label}入口检查失败：{exc}"

    def _recovery_item(self, candidate: TaskRecoveryAvailability) -> TaskCenterItem:
        available = candidate.recoverable and self._recovery_intents.supports(candidate.job_type)
        reason = candidate.reason_message
        if candidate.recoverable and not available:
            reason = "检查点有效，但对应功能尚未注册恢复处理器。"
        return TaskCenterItem(
            source="recovery",
            key=candidate.storage_key,
            run_id=candidate.run_id,
            display_name=candidate.display_name,
            state_label="可恢复" if available else candidate.reason_code,
            revision=candidate.checkpoint_revision,
            available_actions=TaskActionAvailability(recover=available),
            reason_message=reason or candidate.reason_code,
        )

    def _find_history(self, item: TaskCenterItem, actor: OwnerRef) -> TaskHistoryRecord:
        for record in self._history.list(actor):
            if record.run_id == item.key:
                if item.revision != record.terminal_revision:
                    break
                return record
        raise TaskCenterActionError("history_stale", "历史记录已变化，请刷新任务目录后重试。")

    def _find_recovery(self, item: TaskCenterItem, actor: OwnerRef) -> TaskRecoveryAvailability:
        for candidate in self._recovery.list(actor):
            if candidate.storage_key == item.key:
                if item.revision != candidate.checkpoint_revision:
                    break
                return candidate
        raise TaskCenterActionError("recovery_stale", "恢复记录已变化，请刷新任务目录后重试。")
