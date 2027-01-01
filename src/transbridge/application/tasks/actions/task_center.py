# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import logging

from ..activity import TaskActionAvailability, TaskNavigationIntent
from ..history import TaskHistoryPort, TaskHistoryRecord
from ..models import OwnerRef
from ..recovery import RecoveryCatalog, TaskRecoveryAvailability
from ..retry import TaskRetryContext, TaskRetryIntentRegistry
from .contracts import TaskCenterAction, TaskCenterActionError, TaskCenterActionResult, TaskCenterItem
from .navigation import TaskHistoryNavigationRegistry
from .recovery import TaskRecoveryIntentRegistry

_logger = logging.getLogger(__name__)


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
                raise TaskCenterActionError("action_unavailable", "此任务已无法恢复。")
            return TaskCenterActionResult(job_ref=self._recovery_intents.recover(candidate, actor))

        if item.source != "history":
            raise TaskCenterActionError("action_source_mismatch", "此操作只能用于不可变历史记录。")
        record = self._find_history(item, actor)
        if action is TaskCenterAction.RETRY:
            projected = self._history_item(record, actor, retry_context)
            if projected.retry_requires_preparation != item.retry_requires_preparation:
                raise TaskCenterActionError("action_unavailable", "重试方式已变化，请重新选择。")
            if projected.retry_requires_preparation:
                intent = self.validate_preparation(record, actor)
                if intent.retry_failed_files != item.retry_failed_files:
                    raise TaskCenterActionError("action_unavailable", "重试范围已变化，请重新选择。")
                return TaskCenterActionResult(navigation=intent)
            if not projected.available_actions.retry or retry_context is None:
                raise TaskCenterActionError("action_unavailable", projected.reason_message or "此任务当前不可重试。")
            return TaskCenterActionResult(job_ref=self._retry_intents.retry(record, retry_context))
        if action in {TaskCenterAction.OPEN_RESULT, TaskCenterAction.OPEN_LOG}:
            intent = self._navigators.resolve(record, actor, action)
            if intent is None:
                raise TaskCenterActionError("navigation_unavailable", "任务结果或诊断当前不可用。")
            return TaskCenterActionResult(navigation=intent)
        raise TaskCenterActionError("action_unknown", f"未知任务操作：{action}")

    def validate_preparation(self, record: TaskHistoryRecord, actor: OwnerRef) -> TaskNavigationIntent:
        """Recheck the selected record at dispatch without rebuilding the entire catalog."""
        if self._request_preflight is not None:
            self._request_preflight(record.run_id, record.owner, actor)
        intent = self._navigators.prepare_retry(record, actor)
        if intent is None:
            raise TaskCenterActionError("action_unavailable", "此任务当前无法重新准备。")
        return intent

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
            except Exception:
                _logger.exception("Could not check task preparation run=%s", record.run_id)
                preparation_reason = "暂时无法确认能否重试。"
        actions = TaskActionAvailability(
            retry=retry or preparation is not None, open_result=result is not None, open_log=log is not None
        )
        retry_failed_files = preparation is not None and preparation.retry_failed_files
        reason = "仅处理上次导出失败且可重试的文件。" if retry_failed_files else ""
        if preparation and not retry_failed_files:
            reason = "重新准备时，请核对要处理的内容和范围。"
        if not any((actions.retry, actions.open_result, actions.open_log)):
            navigation_reason = result_reason or log_reason or preparation_reason
            if navigation_reason:
                reason = navigation_reason
            elif self._retry_intents.supports(record.job_type) and retry_context is None:
                reason = "缺少原任务的输入内容，无法重试。"
            else:
                reason = "此任务当前没有可用操作。"
        return TaskCenterItem(
            source="history",
            key=record.run_id,
            run_id=record.run_id,
            display_name=record.display_name,
            state_label="partial" if record.partial else record.state.value,
            revision=record.terminal_revision,
            available_actions=actions,
            reason_message=reason,
            retry_requires_preparation=preparation is not None,
            retry_failed_files=retry_failed_files,
        )

    def _navigation_availability(
        self,
        record: TaskHistoryRecord,
        actor: OwnerRef,
        action: TaskCenterAction,
    ) -> tuple[TaskNavigationIntent | None, str]:
        try:
            return self._navigators.resolve(record, actor, action), ""
        except Exception:
            _logger.exception("Could not locate task data run=%s action=%s", record.run_id, action)
            label = "结果" if action is TaskCenterAction.OPEN_RESULT else "诊断"
            return None, f"暂时无法查看任务{label}。"

    def _recovery_item(self, candidate: TaskRecoveryAvailability) -> TaskCenterItem:
        available = candidate.recoverable and self._recovery_intents.supports(candidate.job_type)
        reason = "" if available else "此任务当前无法恢复。"
        if candidate.run_id is None:
            reason = "无法读取恢复记录。"
        return TaskCenterItem(
            source="recovery",
            key=candidate.storage_key,
            run_id=candidate.run_id,
            display_name="任务恢复记录" if candidate.job_type == "unknown" else candidate.display_name,
            state_label="可恢复" if available else "暂不可恢复",
            revision=candidate.checkpoint_revision,
            available_actions=TaskActionAvailability(recover=available),
            reason_message=reason,
        )

    def _find_history(self, item: TaskCenterItem, actor: OwnerRef) -> TaskHistoryRecord:
        for record in self._history.list(actor):
            if record.run_id == item.key == item.run_id:
                if item.revision != record.terminal_revision:
                    break
                return record
        raise TaskCenterActionError("history_stale", "历史记录已变化或不存在。")

    def _find_recovery(self, item: TaskCenterItem, actor: OwnerRef) -> TaskRecoveryAvailability:
        for candidate in self._recovery.list(actor):
            if candidate.storage_key == item.key:
                if item.revision != candidate.checkpoint_revision or item.run_id != candidate.run_id:
                    break
                return candidate
        raise TaskCenterActionError("recovery_stale", "恢复记录已变化或不存在。")
