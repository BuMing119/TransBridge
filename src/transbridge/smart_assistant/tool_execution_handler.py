# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""ToolExecutionHandler — 工具执行与护栏管理。

从 ChatWidget 提取，遵循 ADR-008 代码分层。
通过回调与 UI 层通信，不持有 ChatWidget 引用。
"""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
import logging
import time

from transbridge.application.security.hitl import ConfirmationAuthority
from transbridge.application.tools.contracts import ToolInvocation
from transbridge.smart_assistant.reflexion.retry_executor import ToolRetryExecutor
from transbridge.smart_assistant.reflexion.retry_handler import RetryHandler
from transbridge.smart_assistant.step_execution import execute_retrying_step, reject_step
from transbridge.smart_assistant.tool_observation_publisher import ToolObservationPublisher
from transbridge.smart_assistant.tools.base import ToolResult

from .card_approval import CardApproval
from .tool_confirmation import confirmation_rejection

logger = logging.getLogger(__name__)

DETACHED_WRITE_TOOLS = frozenset({"upload_entries", "manage_entry_labels", "export_artifact"})


def needs_tool_worker(name, *, writes_only=False) -> bool:
    """Keep waiting for a desktop task off Qt, including path-confirmed reads."""
    from .tool_registry import ToolRegistry, is_desktop_task

    if name in DETACHED_WRITE_TOOLS:
        return True
    spec = ToolRegistry.get(name)
    return is_desktop_task(spec) and (not writes_only or spec.permission != "read")


@dataclass(frozen=True)
class DetachedToolResult:
    """Worker-safe result awaiting conversation and UI finalization."""

    step: dict
    result: ToolResult
    retry_messages: tuple[str, ...] = ()
    source_step: dict | None = None


class ToolExecutionHandler:
    """工具查找、权限检查、执行编排、重试、结果处理。

    仅通过回调函数与 UI 层交互，不直接操作任何 QWidget。
    """

    def __init__(
        self,
        ctx,
        conversation_manager,
        *,
        on_system_message: Callable[[str], None] | None = None,
        on_plan_card: Callable[[list], None] | None = None,
        on_tool_card: Callable[[dict], None] | None = None,
        on_batch_tool_card: Callable[[list], None] | None = None,
        on_plan_confirmed: Callable[[list], None] | None = None,
        on_step_completed: Callable[[], None] | None = None,
        on_tool_result: Callable[[dict, ToolResult], None] | None = None,
        on_task_started: Callable[[str, str], None] | None = None,
        on_confirm_permission: Callable[[str, str], bool] | None = None,
        choose_artifact_output: Callable | None = None,
        retry_handler: RetryHandler | None = None,
        llm_client_provider: Callable[[], object] | None = None,
        request_context_provider: Callable[[], object] | None = None,
        edit_review_for: Callable[[dict], object | None] | None = None,
    ):
        self._ctx = ctx
        self._request_context_provider = request_context_provider
        self._edit_review_for = edit_review_for
        self._conversation = conversation_manager
        self._middlewares: list | None = None

        # 回调注入
        self._on_system_message = on_system_message or (lambda _: None)
        self._on_plan_card = on_plan_card or (lambda _: None)
        self._on_tool_card = on_tool_card or (lambda _: None)
        self._on_batch_tool_card = on_batch_tool_card or (lambda _: None)
        self._on_plan_confirmed = on_plan_confirmed or (lambda _: None)
        self._on_step_completed = on_step_completed or (lambda: None)
        self._on_tool_result = on_tool_result or (lambda _step, _result: None)
        self._on_task_started = on_task_started or (lambda _task_id, _run_id: None)
        self._on_confirm_permission = on_confirm_permission
        self._choose_artifact_output = choose_artifact_output
        self._confirmation_authority = ConfirmationAuthority(ttl_seconds=60.0)
        self._card: CardApproval | None = None
        self._fallback_owner_id = f"gui:{id(ctx)}"
        self._observations = ToolObservationPublisher(conversation_manager, self._on_tool_result)
        self._retry_handler = retry_handler or RetryHandler(llm_client_provider=llm_client_provider)
        self._retry_executor = ToolRetryExecutor(self._retry_handler)

    @property
    def retry_handler(self) -> RetryHandler:
        """Shared analyzer used by both ReAct and Plan execution paths."""
        return self._retry_handler

    # ── 护栏 ──────────────────────────────────────────────

    def _ensure_middlewares(self) -> list:
        """B1: 延迟构建护栏中间件链，遵循用户配置。"""
        if self._middlewares is not None:
            return self._middlewares
        try:
            from transbridge.paratranz.config_manager import LLMConfig

            cfg = LLMConfig.load_from_file()
        except Exception as e:
            logger.warning("护栏配置加载失败，使用默认护栏链: %s", e)
            from transbridge.smart_assistant.tools.base import _build_guard_chain

            self._middlewares = _build_guard_chain() or []
            return self._middlewares

        from transbridge.smart_assistant.guardrails import (
            InputValidationGuard,
            OutputValidationGuard,
            PermissionGuard,
        )

        middlewares = []
        if getattr(cfg, "guardrails_enable_input_validation", True):
            middlewares.append(InputValidationGuard(getattr(cfg, "guardrails_max_input_size", 102400)))
        middlewares.append(
            PermissionGuard(
                write_require_confirm=getattr(cfg, "guardrails_write_require_confirm", False),
            )
        )
        if getattr(cfg, "guardrails_enable_output_validation", True):
            middlewares.append(OutputValidationGuard())
        self._middlewares = middlewares
        return middlewares

    def ensure_middlewares(self) -> list:
        """Return the lazily composed middleware chain through a public port."""
        return self._ensure_middlewares()

    # ── 权限检查 ──────────────────────────────────────────

    def clear_card(self):
        self._card = None

    def prepare_card(self, steps, mode):
        self._card = CardApproval(steps, mode, self.build_execution_context())

    def approve_card(self, steps):
        if self._card is not None:
            self._card.approve(steps, self.build_execution_context())

    # ── 执行上下文构建 ──────────────────────────────────

    def build_execution_context(self):
        """构建工具执行上下文 (ExecutionContext)。"""
        from transbridge.smart_assistant.tools.base import ExecutionContext
        from transbridge.smart_assistant.tools.task_manager import TaskManager

        request_context = self._current_request_context()
        owner_id = (
            getattr(request_context, "owner_id", "") or getattr(self._ctx, "owner_id", "") or self._fallback_owner_id
        )
        context = ExecutionContext(
            app_context=self._ctx,
            task_manager=TaskManager(),
            request_context=request_context,
            owner_id=owner_id,
            plan_hash=getattr(self._ctx, "plan_hash", ""),
            confirmation_authority=self._confirmation_authority,
        )
        provider = getattr(self, "assistant_gate_provider", None)
        context.choose_artifact_output = self._choose_artifact_output
        if provider is not None:
            context.assistant_gate = provider()
            context.assistant_required = True
        if self._card is not None and self._card.applies(context):
            context.card_approval = self._card
        return context

    def _build_execution_context(self):
        return self.build_execution_context()

    def _current_request_context(self):
        if self._request_context_provider is not None:
            return self._request_context_provider()
        return getattr(self._ctx, "request_context", None)

    # ── 权限预检查 ──────────────────────────────────────

    def _check_permission(
        self,
        step: dict,
        middlewares: list,
        exec_ctx,
        skip_react_continue: bool,
        mode: str,
    ) -> tuple:
        """CR3: ReAct/Plan 权限预检查。

        Args:
            step: 工具步骤字典。
            middlewares: 护栏中间件链。
            exec_ctx: 执行上下文。
            skip_react_continue: 是否跳过 ReAct 继续触发。
            mode: "react" 或 "plan"。

        Returns:
            (allowed, filtered_middlewares): allowed 为 False 表示用户拒绝，
            权限结果已通过 _handle_result 处理。
        """
        from transbridge.smart_assistant.guardrails.permission import PermissionGuard

        perm_guard = next((mw for mw in middlewares if isinstance(mw, PermissionGuard)), None)
        if perm_guard is None:
            return True, middlewares

        if exec_ctx.card_approval is not None and exec_ctx.card_approval.bind(exec_ctx, step):
            # The normal middleware consumes this exact token once, just before execution.
            return True, middlewares
        perm_result = perm_guard.before_execute(step, exec_ctx)
        if perm_result.allowed or not perm_result.requires_confirmation:
            return True, middlewares

        tool_name = step.get("tool", "?")
        perm_label = "管理级" if perm_result.requires_confirmation == "admin" else "写入级"
        if self._on_confirm_permission is None:
            result = ToolResult.fail(
                f"缺少确认通道，拒绝{perm_label}操作: {tool_name}",
                error_category="permission",
                error_code="CONFIRMATION_CHANNEL_UNAVAILABLE",
            )
            result = reject_step(step, exec_ctx, result)
            self._handle_result(step, result, skip_react_continue=skip_react_continue, mode=mode)
            return False, middlewares

        invocation = ToolInvocation(
            tool_name=tool_name,
            arguments=step.get("args", {}),
            owner_id=exec_ctx.owner_id,
            plan_hash=exec_ctx.plan_hash,
        )
        started = time.monotonic()
        from .tool_registry import ToolRegistry

        confirmed = self._on_confirm_permission("操作确认", f"确认执行“{ToolRegistry.get(tool_name).display_name}”？")
        elapsed = time.monotonic() - started
        request_context = self._current_request_context()
        rejection = confirmation_rejection(
            tool_name,
            perm_label,
            initial_context=exec_ctx.request_context,
            current_context=request_context,
            confirmed=confirmed,
            elapsed=elapsed,
            ttl=self._confirmation_authority.ttl_seconds,
        )
        if rejection is not None:
            result = reject_step(step, exec_ctx, rejection)
            self._handle_result(step, result, skip_react_continue=skip_react_continue, mode=mode)
            return False, middlewares

        exec_ctx.confirmation_token = self._confirmation_authority.issue(
            owner_id=invocation.owner_id,
            request_hash=invocation.request_hash,
        )
        # Re-read mutable GUI context after the callback. Owner/plan changes make
        # the issued token fail closed when PermissionGuard consumes it.
        exec_ctx.request_context = request_context
        exec_ctx.owner_id = (
            getattr(request_context, "owner_id", "") or getattr(self._ctx, "owner_id", "") or self._fallback_owner_id
        )
        exec_ctx.plan_hash = getattr(self._ctx, "plan_hash", "")
        return True, middlewares

    # ── 重试执行 ──────────────────────────────────────

    def _execute_with_retry(
        self,
        spec,
        step: dict,
        middlewares: list,
        exec_ctx,
        *,
        on_retry: Callable[[int, int, ToolResult], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> ToolResult:
        """Execute a tool through the shared bounded Reflexion coordinator.

        Args:
            spec: 工具注册信息。
            step: 工具步骤字典（含 args 等参数）。
            middlewares: 已过滤的护栏中间件链。
            exec_ctx: 执行上下文。

        Returns:
            最终执行结果 (ToolResult)。
        """
        return execute_retrying_step(
            spec,
            step,
            exec_ctx,
            middlewares,
            self._retry_executor,
            cancelled=cancelled,
            on_retry=on_retry
            or (
                lambda next_attempt, max_attempts, result: logger.debug(
                    "Retrying %s (%d/%d)", spec.name, next_attempt, max_attempts
                )
            ),
        )

    def can_execute_detached(self, steps: list[dict]) -> bool:
        """Return whether all steps are safe to run away from the GUI thread."""
        from .tool_registry import ToolRegistry

        if not steps:
            return False
        for step in steps:
            spec = ToolRegistry.get(step.get("tool", ""))
            if (
                spec is None
                or not spec.execute
                or not getattr(spec, "available", True)
                or getattr(spec, "permission", "read") != "read"
                or getattr(spec, "require_confirmation", False)
                or getattr(spec, "is_long_running", False)
            ):
                return False
        return True

    def execute_steps_detached(
        self,
        steps: list[dict],
        on_retry_message: Callable[[str], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> tuple[DetachedToolResult, ...]:
        """Execute prequalified read-only steps without touching UI or conversation state."""
        from .tool_registry import ToolRegistry

        completed: list[DetachedToolResult] = []
        execution_context = self._build_execution_context()
        for original_step in steps:
            if cancelled is not None and cancelled():
                if execution_context.assistant_gate is not None:
                    execution_context.assistant_gate.interrupt_steps()
                break
            step = deepcopy(original_step)
            spec = ToolRegistry.get(step.get("tool", ""))
            if spec is None or not self.can_execute_detached([step]):
                completed.append(
                    DetachedToolResult(
                        step,
                        reject_step(
                            step, execution_context, ToolResult.fail(f"工具不支持后台执行: {step.get('tool', '?')}")
                        ),
                        source_step=original_step,
                    )
                )
                continue
            retry_messages: list[str] = []

            def report_retry(next_attempt, max_attempts, failure, name=spec.name):
                message = f"Retrying {name} ({next_attempt}/{max_attempts})"
                if on_retry_message is None:
                    retry_messages.append(message)
                else:
                    on_retry_message(message)

            result = self._execute_with_retry(
                spec,
                step,
                self._ensure_middlewares(),
                execution_context,
                on_retry=report_retry,
                cancelled=cancelled,
            )
            completed.append(DetachedToolResult(step, result, tuple(retry_messages), source_step=original_step))
        return tuple(completed)

    def complete_detached(self, completed: tuple[DetachedToolResult, ...]) -> bool:
        """Finalize detached results on the owning UI thread."""
        delivered = False
        for item in completed:
            for message in item.retry_messages:
                logger.debug("%s", message)
            displayed = self._handle_result(
                item.step, item.result, skip_react_continue=True, result_step=item.source_step
            )
            delivered = delivered or displayed
        return delivered

    def report_unavailable_results(self, steps: list[dict], message: str, *, unknown_write=False) -> bool:
        """Report missing worker outcomes without inventing a business observation."""
        delivered = False
        for step in steps:
            code = "OUTCOME_UNKNOWN" if unknown_write else "RESULT_UNAVAILABLE"
            delivered = self._on_tool_result(step, ToolResult.fail(message, error_code=code)) or delivered
        return delivered

    # ── 单步执行 ──────────────────────────────────────────

    def _prepare_step(self, step, *, skip_react_continue, mode, capture=None):
        """Capture the caller and obtain any required permission on the GUI thread."""
        tool_name = step.get("tool", "?")
        from .tool_registry import ToolRegistry

        spec = ToolRegistry.get(tool_name)

        if not spec or not spec.execute:
            result = ToolResult.fail(f"未知工具: {tool_name}")
            result = reject_step(step, self._build_execution_context(), result)
            self._handle_result(step, result, skip_react_continue=skip_react_continue, mode=mode)
            return result
        if not getattr(spec, "available", True):
            result = ToolResult.fail(
                f"工具能力不可用: {getattr(spec, 'unavailable_reason', '')}",
                error_category="config",
                error_code="CAPABILITY_UNAVAILABLE",
            )
            result = reject_step(step, self._build_execution_context(), result)
            self._handle_result(step, result, skip_react_continue=skip_react_continue, mode=mode)
            return result

        exec_ctx = self._build_execution_context()
        if self._edit_review_for is not None:
            from .operation_preview import bind_entry_edit_review

            try:
                bind_entry_edit_review(step, exec_ctx, self._edit_review_for)
            except ValueError as exc:
                result = reject_step(step, exec_ctx, ToolResult.fail(str(exc), error_code="EDIT_REVIEW_STALE"))
                self._handle_result(step, result, skip_react_continue=skip_react_continue, mode=mode)
                return result
        middlewares = self._ensure_middlewares()
        if capture is not None:
            try:
                capture(step.get("args", {}), exec_ctx)
            except Exception as exc:
                from .tools.diagnostics import technical_error

                result = reject_step(
                    step,
                    exec_ctx,
                    ToolResult.fail(
                        technical_error(exc),
                        error_code="UPLOAD_TARGET_INVALID" if tool_name == "upload_entries" else "LABEL_SCOPE_INVALID",
                    ),
                )
                self._handle_result(step, result, skip_react_continue=skip_react_continue, mode=mode)
                return result

        allowed, middlewares = self._check_permission(
            step,
            middlewares,
            exec_ctx,
            skip_react_continue=skip_react_continue,
            mode=mode,
        )
        if not allowed:
            return None

        return spec, middlewares, exec_ctx

    def prepare_detached_write(self, step, cancel_event):
        """Confirm the operation on Qt, then prepare its invocation for the shared worker."""
        from transbridge.application.tasks import CancellationToken
        from transbridge.paratranz.file_transport import UploadCancellation

        from .tools._editor_labels import capture_label_scope
        from .tools._project_upload import capture_upload_target

        name = step.get("tool")
        if not needs_tool_worker(name):
            raise ValueError("工具不支持确认后后台执行。")
        upload = name == "upload_entries"
        prepared = self._prepare_step(
            step,
            skip_react_continue=True,
            mode="react",
            capture={"upload_entries": capture_upload_target, "manage_entry_labels": capture_label_scope}.get(name),
        )
        if not isinstance(prepared, tuple):
            return None  # Rejection has already been delivered on the GUI thread.
        spec, middlewares, exec_ctx = prepared
        exec_ctx.cancellation_token = UploadCancellation(cancel_event) if upload else CancellationToken(cancel_event)
        frozen = deepcopy(step)

        def run():
            result = self._execute_with_retry(spec, frozen, middlewares, exec_ctx, cancelled=cancel_event.is_set)
            return (DetachedToolResult(frozen, result, source_step=step),)

        return run

    def execute_step(self, step: dict, skip_react_continue: bool = False, mode: str = "react") -> ToolResult | None:
        """Execute a tool through the same confirmation and request-admission chain."""
        prepared = self._prepare_step(step, skip_react_continue=skip_react_continue, mode=mode)
        if not isinstance(prepared, tuple):
            return prepared
        spec, middlewares, exec_ctx = prepared
        result = self._execute_with_retry(spec, step, middlewares, exec_ctx)
        awaiting_task = False
        if getattr(spec, "is_long_running", False) and getattr(result, "success", False):
            data = getattr(result, "data", None)
            task_id = str(data.get("task_id", "")) if isinstance(data, dict) else ""
            if task_id:
                status = exec_ctx.task_manager.get_status(task_id)
                run_id = str(status.get("run_id", ""))
                if run_id:
                    self._on_task_started(task_id, run_id)
                    awaiting_task = True
        self._handle_result(
            step,
            result,
            skip_react_continue=skip_react_continue or awaiting_task,
            mode=mode,
        )
        return result

    # ── 结果处理 ──────────────────────────────────────────

    def _handle_result(
        self,
        step: dict,
        result,
        skip_react_continue: bool = False,
        mode: str = "react",
        *,
        result_step: dict | None = None,
    ) -> bool:
        """统一处理工具执行结果，使用 ToolResult.to_observation() 生成富文本观察。

        Args:
            step: 工具步骤字典。
            result: 执行结果。
            skip_react_continue: 为 True 时不触发 ReAct 继续（批量场景由调用方统一触发）。
            mode: "react" 或 "plan"，plan 模式下不触发 ReAct 继续。
        """
        delivered = self._observations.publish(step, result, result_step=result_step)

        # FR12: plan 模式下不触发 ReAct 继续；通过 on_step_completed 通知 Controller
        if not skip_react_continue and mode != "plan":
            self._on_step_completed()
        return delivered

    def get_structured_observations(self) -> tuple:
        """Return complete business results, independent from LLM display text."""

        return self._observations.get_structured_observations()

    # ── 自动模式批量执行 ──────────────────────────────────
    # M62: auto_execute_steps 已迁移至 ChatWidget._auto_execute_steps，
    # 统一通过 add_plan_card / add_tool_card / add_batch_tool_card 路由，
    # 消除与 orchestrator._on_finished 双重分发路径。
