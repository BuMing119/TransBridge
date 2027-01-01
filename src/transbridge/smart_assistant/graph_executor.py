# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import copy
import hashlib
import logging
import threading
import time

from transbridge.application.tasks import (
    CancellationToken,
    CheckpointExpectation,
)
from transbridge.config.paratranz import ParatranzConfig

from .checkpoint_manager import CheckpointManager
from .condition_evaluator import ConditionEvaluator
from .graph_checkpoint_identity import checkpoint_expectation, graph_spec_fingerprint
from .graph_execution_state import GraphExecutionState
from .graph_loop_scope import LoopScope
from .graph_routing import GraphRouting, prepare_routes
from .graph_tasks import GraphTaskAwaiter
from .graph_termination import TERMINATE_CHOICE, blocked_by_termination, confirmation_result, saved_loop_termination
from .graph_types import ActionNode, ConditionNode, GraphSpec, HumanConfirmNode, LoopNode, StepResult as StepResult
from .step_plan_compiler import compile_step_plan
from .tool_registry import is_desktop_task

logger = logging.getLogger(__name__)


class GraphCheckpointFault(RuntimeError):
    """Fault-injection exception that must escape result conversion."""


class GraphExecutor:
    """统一执行引擎：DAG 拓扑排序 + 层级并行执行 + 安全护栏中间件。

    ADR-008: 后端核心不依赖 PyQt6。信号机制替换为回调列表，调用方通过
    on_* 方法注册回调，跨线程安全由调用方保证。
    """

    _MAX_WORKERS = 5
    _CONFIRM_TIMEOUT = 300.0
    _MAX_DISPATCH_DEPTH = 50
    _SAFE_SERIALIZE_MAX_CHARS = 2000

    def __init__(self, tool_registry, ctx, middlewares=None, *, checkpoint_manager=None, retry_handler=None):
        self._registry = tool_registry
        self._ctx = ctx
        self._cancelled = threading.Event()
        from transbridge.smart_assistant.reflexion.retry_executor import ToolRetryExecutor
        from transbridge.smart_assistant.reflexion.retry_handler import RetryHandler

        self._retry_handler = retry_handler or RetryHandler()
        self._retry_executor = ToolRetryExecutor(self._retry_handler)
        # B3 FIX: 优先使用传入的 middlewares，无传参时 fallback 到默认链
        if middlewares:
            self._guards = list(middlewares)
        else:
            from transbridge.smart_assistant.tools.base import _build_guard_chain

            self._guards = _build_guard_chain() or []
        self._pending_decisions: dict[str, str] = {}
        # m9: Condition 替代忙等轮询
        self._decision_cv = threading.Condition()
        # M8: _paused 改为实例级属性，不同会话独立暂停
        self._paused = threading.Event()
        self._pause_cv = threading.Condition()
        from .tools.task_manager import TaskManager

        self._tasks = GraphTaskAwaiter(TaskManager(), self._cancelled, self._paused)
        # m11: 复用 ThreadPoolExecutor
        self._executor = ThreadPoolExecutor(max_workers=self._MAX_WORKERS)
        # ADR-008: 回调列表替代 pyqtSignal
        self._on_step_started: list[Callable] = []
        self._on_step_finished: list[Callable] = []
        self._on_all_finished: list[Callable] = []
        self._on_progress: list[Callable] = []
        self._on_step_retrying: list[Callable] = []
        self._on_step_requires_confirmation: list[Callable] = []

        # Story 01: 组合 ConditionEvaluator 和 CheckpointManager
        self._condition_evaluator = ConditionEvaluator()
        self._checkpoint_manager = checkpoint_manager or CheckpointManager(self._default_checkpoint_dir())

    def cancel(self) -> None:
        self._cancelled.set()
        self._tasks.control("cancel")
        with self._pause_cv:
            self._pause_cv.notify_all()

    def shutdown(self, *, wait: bool = True):
        """关闭线程池，释放线程资源。"""
        if hasattr(self, "_executor") and self._executor:
            try:
                self._executor.shutdown(wait=wait, cancel_futures=True)
            except RuntimeError:
                # Already shut down, ignore
                pass

    def _default_checkpoint_dir(self):
        from pathlib import Path

        project_dir = getattr(self._ctx, "project_path", None) or Path(ParatranzConfig.get_data_dir())
        return Path(project_dir) / "checkpoints"

    # ── 回调注册 (ADR-008) ────────────────────────────────────

    def on_step_started(self, callback: Callable) -> None:
        """注册步骤开始回调。callback(step_id: int, tool_name: str)。"""
        self._on_step_started.append(callback)

    def on_step_finished(self, callback: Callable) -> None:
        """注册步骤完成回调。callback(result: StepResult)。"""
        self._on_step_finished.append(callback)

    def on_all_finished(self, callback: Callable) -> None:
        """注册全部完成回调。callback(results: list[StepResult])。"""
        self._on_all_finished.append(callback)

    def on_progress(self, callback: Callable) -> None:
        """注册进度回调。callback(completed: int, total: int)。"""
        self._on_progress.append(callback)

    def on_step_retrying(self, callback: Callable) -> None:
        """注册重试回调。callback(step_id: int, attempt: int)。"""
        self._on_step_retrying.append(callback)

    def on_step_requires_confirmation(self, callback: Callable) -> None:
        """注册确认请求回调。callback(node_id: str, prompt: str, choices: list)。"""
        self._on_step_requires_confirmation.append(callback)

    @staticmethod
    def _emit(callbacks: list[Callable], *args) -> None:
        """安全触发回调列表。单个回调异常不影响其余回调。"""
        for cb in callbacks:
            try:
                cb(*args)
            except Exception:
                pass

    # ── 决策注入 ──────────────────────────────────────────────

    def provide_decision(self, node_id: str, choice: str) -> None:
        self._pending_decisions[node_id] = choice
        with self._decision_cv:
            self._decision_cv.notify_all()

    def _wait_if_paused(self) -> bool:
        with self._pause_cv:
            while self._paused.is_set() and not self._cancelled.is_set():
                self._pause_cv.wait(timeout=0.5)
        return not self._cancelled.is_set()

    # ── 确认等待 ──────────────────────────────────────────────

    def _await_decision(self, node_id: str, default: str = "跳过") -> str | None:
        """等待用户确认决策。返回决策值，超时/取消时返回 None。"""
        waited = 0.0
        while node_id not in self._pending_decisions and waited < self._CONFIRM_TIMEOUT:
            if self._cancelled.is_set():
                return None
            with self._decision_cv:
                self._decision_cv.wait(timeout=0.5)
            waited += 0.5
        return self._pending_decisions.pop(node_id, default)

    # ── 护栏链 ────────────────────────────────────────────────

    def _run_guard_chain(
        self, step: dict, exec_ctx, step_id: int, tool_name: str, start_time: float, agent_instance_id: str
    ) -> tuple[StepResult | None, dict]:
        """执行 before 护栏中间件链。

        Returns:
            (early_result, current_step): early_result 非 None 表示被护栏阻断，
            调用方应直接返回该 StepResult；current_step 为可能被修改后的 step 副本。
        """
        from .tools.terminology_approval import REVIEW_ACTIONS, record_review

        current_step = dict(step)
        for mw in self._guards:
            guard_result = mw.before_execute(step, exec_ctx)
            if not guard_result.allowed:
                if guard_result.requires_confirmation:
                    perm_label = "管理级" if guard_result.requires_confirmation == "admin" else "写入级"
                    node_id = f"step_{step_id}"
                    self._emit(
                        self._on_step_requires_confirmation,
                        node_id,
                        f"确认执行“{self._registry.get(tool_name, namespace=None).display_name}”？",
                        ["继续", "跳过"],
                    )
                    decision = self._await_decision(node_id, default="跳过")
                    if decision is None:
                        return (
                            StepResult(
                                step_id=step_id,
                                tool=tool_name,
                                success=False,
                                message="已取消",
                                duration_ms=int((time.monotonic() - start_time) * 1000),
                                agent_instance_id=agent_instance_id,
                            ),
                            current_step,
                        )
                    if decision != "继续":
                        return (
                            StepResult(
                                step_id=step_id,
                                tool=tool_name,
                                success=False,
                                message=f"用户拒绝{perm_label}操作: {tool_name}",
                                data={"status": "declined"},
                                duration_ms=int((time.monotonic() - start_time) * 1000),
                                agent_instance_id=agent_instance_id,
                            ),
                            current_step,
                        )
                    if tool_name in REVIEW_ACTIONS:
                        record_review(exec_ctx, step)
                else:
                    return (
                        StepResult(
                            step_id=step_id,
                            tool=tool_name,
                            success=False,
                            message=f"护栏拒绝: {guard_result.reason}",
                            duration_ms=int((time.monotonic() - start_time) * 1000),
                            agent_instance_id=agent_instance_id,
                        ),
                        current_step,
                    )
            elif tool_name in REVIEW_ACTIONS and getattr(guard_result, "code", "") == "CONFIRMED":
                record_review(exec_ctx, step)
            if guard_result.modified_args is not None:
                current_step["args"] = guard_result.modified_args
        return (None, current_step)

    # ── 单步执行 ──────────────────────────────────────────────

    def _run_single(self, step: dict, *, node_id: str | None = None) -> StepResult:
        """执行单个步骤，旧图中的角色字段仅用于兼容。"""
        step_id = step["id"]
        tool_name = step.get("tool", "?")
        # C8: 虚拟起始节点 — 不触发回调也不查工具注册表
        if tool_name == "__builtin__noop":
            return StepResult(
                step_id=step_id,
                tool="__builtin__noop",
                success=True,
                message="",
            )
        args = step.get("args", {})
        agent_instance_id = step.get("agent_instance_id", "")

        self._emit(self._on_step_started, step_id, tool_name)
        start = time.monotonic()

        spec = self._registry.get(tool_name, namespace=None)
        if spec is None:
            return StepResult(
                step_id=step_id,
                tool=tool_name,
                success=False,
                message=f"未知工具: {tool_name}",
                duration_ms=int((time.monotonic() - start) * 1000),
                agent_instance_id=agent_instance_id,
            )

        # Before 中间件链
        from transbridge.smart_assistant.tools.base import ExecutionContext
        from transbridge.smart_assistant.tools.task_manager import TaskManager

        raw_ctx = self._ctx
        if isinstance(raw_ctx, ExecutionContext):
            # Preserve the admitted owner/request and captured mutation target across graph steps.
            exec_ctx = copy(raw_ctx)
            if exec_ctx.card_approval is not None:
                exec_ctx.card_approval.bind(exec_ctx, step, node_id=node_id)
            reviews = getattr(raw_ctx, "plan_edit_reviews", None)
            if reviews is not None:
                from .entry_edit_review import EDIT_TOOLS

                if tool_name in EDIT_TOOLS:
                    if reviews.get(node_id) is None:
                        return StepResult(step_id, tool_name, False, "未找到本计划步骤的词条修改预览，请重新确认。")
                    exec_ctx.entry_edit_review = reviews[node_id]
            exec_ctx.task_manager = raw_ctx.task_manager or TaskManager()
        else:
            exec_ctx = ExecutionContext(app_context=raw_ctx, task_manager=TaskManager())

        if is_desktop_task(spec):
            exec_ctx.cancellation_token = CancellationToken(self._cancelled)
        retry_allowed = self._is_retry_allowed(spec, step)
        current_step = step
        if not retry_allowed:
            early_result, current_step = self._run_guard_chain(
                step, exec_ctx, step_id, tool_name, start, agent_instance_id
            )
            if early_result is not None:
                return early_result

        # 工具执行（带 Reflexion 重试）
        raw_result, exec_error = self._execute_tool_with_retry(
            current_step, spec, exec_ctx, start, tool_name, agent_instance_id, args
        )

        if exec_error is not None:
            return exec_error

        if getattr(spec, "is_long_running", False):
            raw_result = self._tasks.resolve(raw_result)
            terminal_data = raw_result.get("data")
            if isinstance(terminal_data, dict) and terminal_data.get("status") == "cancelled":
                self.cancel()

        data = raw_result.get("data")
        if raw_result.get("error_code") == "EDIT_REVIEW_STALE":
            data = {"status": "edit_stale", "failed_items": raw_result.get("failed_items")}
        elif raw_result.get("error_code") == "OUTCOME_UNKNOWN":
            self._cancelled.set()
            data = {**(data if isinstance(data, dict) else {}), "status": "outcome_unknown"}
        final_result = StepResult(
            step_id=step_id,
            tool=tool_name,
            success=raw_result.get("success", True),
            message=raw_result.get("message", ""),
            data=data,
            duration_ms=int((time.monotonic() - start) * 1000),
            agent_instance_id=agent_instance_id,
        )

        # After 中间件链（逆序）
        if not retry_allowed:
            for mw in reversed(self._guards):
                guard_result = mw.after_execute(step, final_result, exec_ctx)
                if not guard_result.allowed:
                    final_result.success = False
                    final_result.message = f"输出校验拒绝: {guard_result.reason}"
                    return final_result
                if guard_result.modified_result is not None:
                    final_result.data = guard_result.modified_result

        return final_result

    def _execute_tool_with_retry(
        self, current_step: dict, spec, exec_ctx, start: float, tool_name: str, agent_instance_id: str, args: dict
    ):
        """执行工具调用并处理 Reflexion 重试循环。

        Returns:
            (raw_result, error_result): 成功时 error_result 为 None，
            失败时 raw_result 为 None。
        """
        from transbridge.smart_assistant.tools.base import execute_with_guardrails

        retry_allowed = self._is_retry_allowed(spec, current_step)
        if retry_allowed:

            def invoke(current_args):
                return execute_with_guardrails(
                    spec,
                    current_args,
                    exec_ctx,
                    middlewares=self._guards,
                    tool_name=tool_name,
                )

        else:

            def invoke(current_args):
                if getattr(exec_ctx, "assistant_gate", None) is not None or getattr(
                    exec_ctx, "assistant_required", False
                ):
                    # The graph already ran its permission and input guards above.
                    return execute_with_guardrails(spec, current_args, exec_ctx, middlewares=[], tool_name=tool_name)
                return spec.execute(current_args, exec_ctx)

        outcome = self._retry_executor.execute(
            current_step,
            invoke,
            retry_allowed=retry_allowed,
            tool_schema=getattr(spec, "parameters", None),
            cancelled=self._cancelled.is_set,
            on_retry=lambda next_attempt, _max_attempts, _result: self._emit(
                self._on_step_retrying, current_step["id"], next_attempt - 1
            ),
        )
        return outcome.result, None

    @staticmethod
    def _is_retry_allowed(spec, step: dict) -> bool:
        return (
            getattr(spec, "permission", "read") == "read"
            and not getattr(spec, "require_confirmation", False)
            and not getattr(spec, "is_long_running", False)
            and step.get("retry", True) is not False
        )

    # ── Graph 编排扩展 (S09/S10) ──────────────────────────────

    def _select_branch(
        self, node: ConditionNode, state: GraphExecutionState, results: dict[str, StepResult], *, scope: LoopScope
    ) -> str:
        key = scope.key(node.node_id)
        target = state.branch(key)
        if target is None:
            matches = self._condition_evaluator.eval_condition(node.condition, results)
            target = node.true_node if matches else node.false_node
            if target:
                state.record_branch(key, target)
        return target

    def _dispatch_node(
        self,
        node,
        node_map: dict,
        state: GraphExecutionState,
        _visited: set | None = None,
        _depth: int = 0,
        *,
        scope: LoopScope,
        inputs: dict[str, StepResult] | None = None,
    ) -> StepResult | None:
        """调度单个图节点：根据节点类型执行相应逻辑。

        C9: _visited 防止环路导致的无限递归，_depth 作为硬上限兜底。
        """
        if _visited is None:
            _visited = set()

        # C9: 递归深度硬上限
        if _depth > self._MAX_DISPATCH_DEPTH:
            logger.warning(
                "调度深度超限 (%d)，节点 %s 终止递归", self._MAX_DISPATCH_DEPTH, getattr(node, "node_id", "?")
            )
            return None

        # C9: 环路检测 — 已访问节点跳过
        if id(node) in _visited:
            logger.warning("检测到调度环路，节点 %s 已存在于调度链中，跳过", node.node_id)
            return None

        _visited.add(id(node))

        # Inline targets and loop children must also honor a pause after a decision.
        if self._cancelled.is_set() or (inputs is not None and not self._wait_if_paused()):
            return None
        if isinstance(node, ActionNode):
            step = {
                "id": self._stable_step_id(node.node_id),
                "tool": node.tool,
                "args": node.args,
                "retry": node.retry,
                "agent": node.agent,
            }
            return self._run_single(step, node_id=node.node_id)
        elif isinstance(node, ConditionNode):
            # Inline conditions (including loop children) own their selected child's result.
            next_id = self._select_branch(node, state, inputs or {}, scope=scope)
            if next_id and next_id in node_map:
                return self._dispatch_node(
                    node_map[next_id], node_map, state, _visited, _depth + 1, scope=scope, inputs=inputs
                )
            return None
        elif isinstance(node, LoopNode):
            return self._dispatch_loop(node, node_map, state, _visited, _depth, scope=scope, inputs=inputs or {})
        elif isinstance(node, HumanConfirmNode):
            key = scope.key(node.node_id)
            decision = state.confirmation(key)
            if decision is None:
                self._emit(self._on_step_requires_confirmation, node.node_id, node.prompt, node.choices)
                decision = self._await_decision(node.node_id, default=node.default_choice)
                if decision is None:
                    return None
                state.record_confirmation(key, decision)
            return confirmation_result(self._stable_step_id(node.node_id), decision)
        return None

    def _dispatch_loop(
        self,
        node: LoopNode,
        node_map: dict,
        state: GraphExecutionState,
        visited: set,
        depth: int,
        *,
        scope: LoopScope,
        inputs: dict[str, StepResult],
    ) -> StepResult | None:
        """Propagate the first failure and count only fully successful iterations."""
        if not scope.prefix:
            stopped_at = saved_loop_termination(node, node_map, state)
            if stopped_at is not None:
                return confirmation_result(self._stable_step_id(stopped_at), TERMINATE_CHOICE)
        iteration, previous = state.loop_position(node, scope=scope)
        if previous is not None and not previous.success:
            return previous
        while iteration < node.max_iterations:
            if previous is not None and self._condition_evaluator.eval_condition(
                node.exit_condition, {node.node_id: previous}
            ):
                return previous
            if not self._wait_if_paused() or not node.sub_nodes:
                return None
            state.start_iteration(scope.key(node.node_id), iteration)
            body = scope.iteration(node.node_id, iteration)
            # Keep partial results local even if another worker saves a checkpoint.
            children: dict[str, StepResult] = {}
            iter_visited = visited.copy()
            for child in node.sub_nodes:
                result = self._dispatch_node(
                    child, node_map, state, iter_visited, depth + 1, scope=body, inputs=children or inputs
                )
                if result is None:
                    return None
                if not result.success:
                    # Cancellation leaves the loop resumable. A failed child terminates it.
                    return None if self._cancelled.is_set() else result
                children[child.node_id] = result
            iteration += 1
            previous = state.complete_iteration(node.node_id, iteration, children, scope=scope)
        return previous

    @staticmethod
    def _stable_step_id(node_id: str) -> int:
        # Plans compiled from numbered steps must report back to those same card rows.
        suffix = node_id.removeprefix("step_")
        if suffix != node_id and suffix.isascii() and suffix.isdigit() and not suffix.startswith("0"):
            return int(suffix)
        return int.from_bytes(hashlib.sha256(node_id.encode("utf-8")).digest()[:4], "big") % 1_000_000

    # ── BFS 层级迭代 ──────────────────────────────────────────

    def _bfs_one_level(
        self, level_nodes: list, node_map: dict, routing: GraphRouting, state: GraphExecutionState
    ) -> None:
        """Run one level against a stable view of the active incoming edges."""
        futures = {}
        results = state.results()
        blocked = blocked_by_termination(routing.graph, results)
        for node in level_nodes:
            failed_dependencies = routing.failed_dependencies(node.node_id, results)
            # A condition may recover from a tool error, but cannot override a user stop.
            if failed_dependencies and (not isinstance(node, ConditionNode) or node.node_id in blocked):
                result = StepResult(
                    self._stable_step_id(node.node_id),
                    getattr(node, "tool", node.node_type),
                    False,
                    f"依赖步骤失败或取消，未执行: {', '.join(failed_dependencies)}",
                )
                count = state.complete_node(node.node_id, result)
                self._emit(self._on_step_finished, result)
                self._emit(self._on_progress, count, routing.total)
                continue
            inputs = None
            if isinstance(node, (ConditionNode, LoopNode)):
                inputs = routing.condition_input(node.node_id, results)
                if node.node_id in routing.conditions:
                    # The queue owns the target. A routing decision has no tool result or step callback.
                    if not self._cancelled.is_set():
                        self._select_branch(node, state, inputs, scope=state.root_scope)
                        state.complete_node(node.node_id, None)
                    continue
            future = self._executor.submit(
                self._dispatch_node, node, node_map, state, scope=state.root_scope, inputs=inputs
            )
            futures[future] = node
        for future in as_completed(futures):
            node = futures[future]
            try:
                r = future.result()
            except GraphCheckpointFault:
                raise
            except Exception as exc:
                # A condition can dispatch a loop. Neither may commit an interrupted traversal.
                if isinstance(node, (LoopNode, ConditionNode)):
                    raise
                r = StepResult(
                    step_id=self._stable_step_id(node.node_id),
                    tool=getattr(node, "tool", "?"),
                    success=False,
                    message=f"异常: {exc}",
                )
            if r is not None:
                count = state.complete_node(node.node_id, r)
                self._emit(self._on_step_finished, r)
                self._emit(self._on_progress, count, routing.total)

    # ── Graph 执行入口 ────────────────────────────────────────

    def execute_graph(
        self,
        graph: GraphSpec,
        *,
        checkpoint_identity: CheckpointExpectation | None = None,
    ) -> list[StepResult]:
        """执行有状态图：BFS 遍历 + 条件路由 + 循环 + HITL + checkpoint。"""
        # Cancellation belongs to this executor lifetime, including admission before entry.
        # An intentional restart/resume uses a fresh executor and its checkpoint identity.

        node_map = {n.node_id: n for n in graph.nodes}
        expected = checkpoint_expectation(graph, self._ctx, checkpoint_identity)
        graph, routes = prepare_routes(graph)
        state = GraphExecutionState(
            self._checkpoint_manager, expected, explicit_routes=routes, root_scope=LoopScope.for_graph(graph)
        )
        completed = state.completed_nodes()
        routing = GraphRouting(graph, routes, completed, state.branch_decisions())
        visited = set(completed)
        pending = [nid for nid in state.pending() if nid in routing.node_ids and nid not in visited]
        if not pending:
            pending = routing.ready_nodes(completed, visited)
            if not pending and graph.entry_node in node_map and graph.entry_node not in completed:
                pending = [graph.entry_node]

        while pending and self._wait_if_paused():
            state.set_frontier(running=pending)
            visited.update(pending)
            level = [node_map[nid] for nid in pending]
            self._bfs_one_level(level, node_map, routing, state)
            completed = state.completed_nodes()
            routing = GraphRouting(graph, routes, completed, state.branch_decisions())
            pending = routing.ready_nodes(completed, visited)
            if self._cancelled.is_set():
                # The next executor must also resume interrupted siblings from this level.
                pending.extend(node.node_id for node in level if node.node_id not in completed)
            state.set_frontier(ready=pending)

        results = state.results()
        final = [results[n.node_id] for n in routing.graph.nodes if n.node_id in completed and n.node_id in results]
        self._emit(self._on_all_finished, final)
        return final

    graph_spec_fingerprint = staticmethod(graph_spec_fingerprint)

    def execute(self, steps: list[dict]) -> list[StepResult]:
        """Check tool availability before scheduling a compiled saved plan."""
        if not steps:
            return []

        # A saved plan can outlive a tool. Check every step before its first side effect.
        for step in steps:
            name = step.get("tool", "?")
            spec = self._registry.get(name)
            if spec is None or getattr(spec, "available", True) is False or getattr(spec, "deprecated", False) is True:
                failure = StepResult(step["id"], name, False, f"计划中的工具已不可用：{name}，请重新规划。")
                self._emit(self._on_all_finished, [failure])
                return [failure]

        graph = compile_step_plan(steps)
        results = self.execute_graph(graph)
        if graph.entry_node == "__start__":
            return [result for result in results if result.tool != "__builtin__noop"]
        return results

    def pause(self) -> None:
        self._paused.set()
        self._tasks.control("pause")

    def resume(self) -> None:
        self._paused.clear()
        self._tasks.control("resume")
        with self._pause_cv:
            self._pause_cv.notify_all()
