# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""ConversationOrchestrator — LLM 轮次编排与流式管理。

从 ChatWidget 提取，遵循 ADR-008 代码分层。
通过回调与 UI 层通信，不持有 ChatWidget 引用。
"""

from collections.abc import Callable
import logging
import os
import threading
import time
from typing import Any

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from transbridge.application.assistant_feedback import Failure, classify_failure, failure_text
from transbridge.application.security import diagnostic_exception_text
from transbridge.infra.llm_request_config import (
    ASSISTANT_OUTPUT_TOKENS,
    resolve_output_tokens,
)
from transbridge.smart_assistant.context_budget import budget_for_config
from transbridge.smart_assistant.conversation_client import ConversationClientCache
from transbridge.smart_assistant.turn_logging import for_binding, record_reply

logger = logging.getLogger(__name__)


def _smart_assistant_max_tokens(config) -> int:
    """Return a Provider-valid output limit for one assistant round."""
    return resolve_output_tokens(
        getattr(config, "provider", ""), getattr(config, "max_output_tokens", 0), default=ASSISTANT_OUTPUT_TOKENS
    )


class _SignalBridge(QObject):
    """Worker→主线程回调桥接器。

    在 worker 线程中调用 _dispatch.emit(callback)，Qt 自动排队到主线程执行。
    """

    _dispatch = pyqtSignal(object)


class ConversationOrchestrator(QObject):
    """LLM 对话编排：轮次管理、流式处理、Worker 生命周期、模式分发。

    所有 UI 操作通过回调注入，不持有任何 QWidget 引用（_SignalBridge 除外）。
    """

    _STREAMING_FLUSH_MS = 50
    _MAX_STREAMING_CHARS = 50000

    def __init__(
        self,
        ctx,
        conversation_manager,
        tool_execution_handler,
        obs_collector=None,
        *,
        # UI 回调
        on_system_message: Callable[[str], None] | None = None,
        on_streaming_bubble_factory: Callable[[], Any] | None = None,
        on_streaming_flush: Callable[[str, Any, bool], None] | None = None,
        on_add_bubble: Callable[[Any], None] | None = None,
        on_scroll_to_bottom: Callable[[], None] | None = None,
        # 响应分发回调
        on_thinking_indicator_show: Callable[[str], None] | None = None,
        on_thinking_indicator_hide: Callable[[], None] | None = None,
        on_auto_execute_steps: Callable[[list, str], None] | None = None,
        on_plan_card: Callable[[list], None] | None = None,
        on_tool_card: Callable[[dict], None] | None = None,
        on_batch_tool_card: Callable[[list], None] | None = None,
        on_end_conversation: Callable[[], None] | None = None,
        on_remove_widget: Callable[[Any], None] | None = None,
        # 错误回调
        on_retry_offer: Callable[[str], None] | None = None,
        # React 深度回调
        on_react_depth_check: Callable[[], bool] | None = None,
        # FR12: SessionController 响应回调
        on_response_parsed: Callable[[dict], None] | None = None,
    ):
        super().__init__(None)
        self._ctx = ctx
        self._conversation = conversation_manager
        self._tool_handler = tool_execution_handler
        self._obs_collector = obs_collector

        # LLM client cache
        self._prompt_builder = None
        self._client_cache = ConversationClientCache()
        self._llm_config_mtime = None
        self._cached_llm_config = None
        self._bound_client = None
        self.main_model = None

        # Worker
        self._worker = None
        self._workers: set[Any] = set()
        self._generation = 0
        self._active_generation: int | None = None
        self._streaming_generation: int | None = None
        self._shutdown_complete = False
        self._react_depth = 0
        self._consecutive_errors = 0

        # Micro-stage temp state
        self._round_messages: list = []
        self._round_max_tokens: int = 0
        self._round_tools: list = []

        # Streaming state
        self._streaming_text = ""
        self._streaming_bubble: Any = None
        self._streaming_dirty = False
        self._auto_mode = False

        # Signal bridge
        self._cb_bridge = _SignalBridge(self)
        self._cb_bridge._dispatch.connect(lambda cb: cb())

        # Streaming timer
        self._streaming_timer = QTimer(self)
        self._streaming_timer.setInterval(self._STREAMING_FLUSH_MS)
        self._streaming_timer.timeout.connect(self._flush_streaming)

        # Callbacks
        self._on_system_message = on_system_message or (lambda _: None)
        self._on_streaming_bubble_factory = on_streaming_bubble_factory or (lambda: None)
        self._on_streaming_flush = on_streaming_flush or (lambda *a: None)
        self._on_add_bubble = on_add_bubble or (lambda _: None)
        self._on_scroll_to_bottom = on_scroll_to_bottom or (lambda: None)
        self._on_thinking_indicator_show = on_thinking_indicator_show or (lambda _: None)
        self._on_thinking_indicator_hide = on_thinking_indicator_hide or (lambda: None)
        self._on_auto_execute_steps = on_auto_execute_steps or (lambda *a: None)
        self._on_plan_card = on_plan_card or (lambda _: None)
        self._on_tool_card = on_tool_card or (lambda _: None)
        self._on_batch_tool_card = on_batch_tool_card or (lambda _: None)
        self._on_end_conversation = on_end_conversation or (lambda: None)
        self._on_remove_widget = on_remove_widget or (lambda _: None)
        self._on_retry_offer = on_retry_offer or self._on_system_message
        self._on_react_depth_check = on_react_depth_check or (lambda: True)
        self._on_response_parsed = on_response_parsed or (lambda _: None)  # FR12

    # ── 客户端管理 ─────────────────────────────────────────

    def _get_prompt_builder(self):
        if self._prompt_builder is None:
            from transbridge.ai_translator.prompt_builder import PromptBuilder

            self._prompt_builder = PromptBuilder()
        return self._prompt_builder

    def _get_llm_client(self):
        from transbridge.config.model_presets import ModelPresetError
        from transbridge.config.paths import get_config_file_path
        from transbridge.paratranz.config_manager import LLMConfig

        if getattr(self, "request_binding", None) is not None:
            # Saved turns must never borrow the global configuration while an
            # admitted client is unavailable or still being prepared.
            raise ModelPresetError("当前对话缺少可用的主模型，请选择模型后重新发送。")
        config_path = get_config_file_path()

        # The stamp also fences in-flight context preparation against configuration edits.
        try:
            current_mtime = os.path.getmtime(config_path)
        except OSError:
            current_mtime = 0

        # A credential-store/environment update need not touch the INI timestamp.
        # Resolve once per requested round; reuse the client only while its connection settings match.
        cfg = LLMConfig.load_from_file()
        self._llm_config_mtime = current_mtime
        self._cached_llm_config = cfg

        return self._client_cache.for_config(cfg)

    def get_llm_client(self):
        """Return the current cached Provider-neutral client through a public port."""
        if self._bound_client is not None:
            return self._bound_client
        return self._get_llm_client()

    # ── Worker 访问（供 panel.closeEvent 使用）──

    @property
    def worker(self):
        return self._worker

    # ── LLM 轮次 ───────────────────────────────────────────

    def model_budget(self, max_tokens, *, context_window=None):
        return budget_for_config(self._cached_llm_config, max_tokens, context_window=context_window)

    def start_round(self) -> None:
        """Stage A: 准备上下文，构建系统提示词。"""
        if self._shutdown_complete:
            return
        # Invalidate scheduled stages and callbacks from the previous round.
        self.cancel_current_round()

        self._generation += 1
        generation = self._generation
        self._active_generation = generation
        self._bound_client = self.main_model = None
        binding = getattr(self, "request_binding", None)
        if getattr(getattr(binding, "admission", None), "model_binding", None) is not None:

            def ready(model, client):
                if self._is_current(generation):
                    self._bound_client = client
                    self._cached_llm_config = model.config
                    self._llm_config_mtime = None
                    self.main_model = model
                    self._start_stage(generation, self._prepare_round)

            def unavailable(exc):
                if self._is_current(generation):
                    for_binding(binding).event("preparation_failed", error=type(exc).__name__)
                    logger.warning("Cannot prepare the admitted main model (%s)", type(exc).__name__)
                    self._on_thinking_indicator_hide()
                    binding.preparation_failed(exc)

            self._on_thinking_indicator_show("准备主模型…")
            self._start_stage(generation, lambda _: binding.context_preparation.prepare_client(ready, unavailable))
            return
        self._start_stage(generation, self._prepare_round)

    def _start_stage(self, generation, stage):
        if not self._is_current(generation):
            return
        try:
            stage(generation)
        except Exception as exc:
            if not self._is_current(generation):
                return
            logger.warning("Cannot start conversation: %s", diagnostic_exception_text(exc))
            self.cancel_current_round()
            self._on_thinking_indicator_hide()
            reason = classify_failure(exc)
            message = failure_text(reason, fallback="无法开始这次对话，请检查模型设置。")
            binding = getattr(self, "request_binding", None)
            if binding is not None:
                binding.fail(message, reason=reason, retry=reason == Failure.NETWORK)
            else:
                self._on_system_message(message)

    def _prepare_round(self, generation):
        client = self.get_llm_client()
        if client is None:
            from transbridge.smart_assistant.service_readiness import service_availability

            reason = service_availability(self._cached_llm_config).message
            binding = getattr(self, "request_binding", None)
            if binding is not None:
                binding.fail(reason)
            else:
                self._on_system_message(reason)
            return

        from transbridge.smart_assistant.round_context import refresh_round_context

        workspace_snapshot = refresh_round_context(self._conversation, self._ctx)

        self._react_depth += 1
        self._on_thinking_indicator_hide()
        self._round_messages = self._conversation.get_transcript()
        cfg = self._cached_llm_config
        from transbridge.smart_assistant.context_runtime import configuration_digest

        self._round_config_digest = configuration_digest(cfg)
        self._round_max_tokens = _smart_assistant_max_tokens(cfg)
        from transbridge.smart_assistant.native_tools import build_native_tool_definitions

        loaded_namespaces = getattr(self._conversation, "get_loaded_tool_namespaces", lambda: ())()
        self._round_tools = build_native_tool_definitions(loaded_namespaces)
        binding = getattr(self, "request_binding", None)
        if binding is not None:
            self._round_max_tokens = self._round_max_tokens or ASSISTANT_OUTPUT_TOKENS
            preparation = getattr(binding, "context_preparation", None)
            if preparation is not None:

                def prepared(result):
                    if not self._is_current(generation):
                        return
                    self._on_thinking_indicator_hide()
                    self._round_messages, self._round_tools = result
                    if self._round_messages:
                        QTimer.singleShot(0, lambda g=generation: self._start_stage(g, self._stage_b))

                def preparation_failed(exc):
                    if self._is_current(generation):
                        for_binding(binding).event("preparation_failed", error=type(exc).__name__)
                        self._on_thinking_indicator_hide()
                        binding.preparation_failed(exc)

                self._on_thinking_indicator_show("准备上下文…")
                preparation.prepare(
                    self._conversation.get_transcript(),
                    self._round_max_tokens,
                    context_window=int(getattr(cfg, "assistant_context_window", 0)),
                    on_ready=prepared,
                    on_error=preparation_failed,
                    workspace_snapshot=workspace_snapshot,
                )
                return
            try:
                self._round_messages, self._round_tools = binding.prepare_model_input(
                    self._conversation.get_transcript(),
                    self._round_max_tokens,
                    context_window=int(getattr(cfg, "assistant_context_window", 0)),
                    workspace_snapshot=workspace_snapshot,
                )
                if not self._round_messages:
                    return
            except Exception as exc:
                binding.preparation_failed(exc)
                return
        else:
            from transbridge.smart_assistant.round_context import legacy_workspace_messages

            self._round_messages = legacy_workspace_messages(self._round_messages, workspace_snapshot)
        try:
            budget_for_config(cfg, self._round_max_tokens).require(self._round_messages, self._round_tools)
        except ValueError as exc:
            message = failure_text(classify_failure(exc), fallback="无法准备本次对话，请检查模型设置。")
            if binding is not None:
                binding.fail(message)
            else:
                self._on_system_message(message)
            return
        QTimer.singleShot(0, lambda g=generation: self._start_stage(g, self._stage_b))

    def _stage_b(self, generation: int) -> None:
        """Stage B: 创建流式气泡。"""
        if not self._is_current(generation):
            return
        self._streaming_text = ""
        self._streaming_generation = generation
        bubble = self._on_streaming_bubble_factory()
        if bubble is not None:
            self._streaming_bubble = bubble
            self._on_add_bubble(bubble)
        QTimer.singleShot(0, lambda g=generation: self._start_stage(g, self._stage_c))

    def _stage_c(self, generation: int) -> None:
        """Stage C: 创建 ChatWorker，绑定回调，启动后台线程。"""
        if not self._is_current(generation):
            return
        from transbridge.smart_assistant.chat_worker import ChatWorker

        client = self.get_llm_client()
        from transbridge.smart_assistant.context_runtime import configuration_digest

        expected_config = getattr(self, "_round_config_digest", None)
        if expected_config is not None and expected_config != configuration_digest(self._cached_llm_config):
            QTimer.singleShot(0, self.start_round)
            return
        messages = getattr(self, "_round_messages", [])
        _max = getattr(self, "_round_max_tokens", 0)
        tools = getattr(self, "_round_tools", [])
        self._round_messages = []
        self._round_max_tokens = 0
        self._round_tools = []

        _bridge = self._cb_bridge

        binding = getattr(self, "request_binding", None)
        worker = ChatWorker(
            client, messages, max_tokens=_max, tools=tools, purpose=getattr(binding, "stage", None) or "execution"
        )
        worker.trace = for_binding(binding)
        self._worker = worker
        self._workers.add(worker)
        worker.on_chunk = lambda chunk, g=generation, w=worker: _bridge._dispatch.emit(
            lambda: self._on_chunk(g, w, chunk)
        )
        worker.on_finished = lambda text, g=generation, w=worker: _bridge._dispatch.emit(
            lambda: self._on_finished(g, w, text)
        )
        worker.on_error = lambda message, g=generation, w=worker: _bridge._dispatch.emit(
            lambda: self._on_error(g, w, message)
        )
        if self._obs_collector:
            from transbridge.smart_assistant.context_usage import connect_usage

            connect_usage(worker, self._obs_collector, _bridge)
        worker.start()

    # ── 流式处理 ───────────────────────────────────────────

    def _on_chunk(self, generation: int, worker, chunk: str) -> None:
        if not self._is_current(generation, worker):
            return
        # M57: Guard against unbounded memory growth on very long responses
        if len(self._streaming_text) >= self._MAX_STREAMING_CHARS:
            return
        self._streaming_text += chunk
        self._streaming_dirty = True
        if not self._streaming_timer.isActive():
            self._streaming_timer.start()

    def _flush_streaming(self) -> None:
        if self._streaming_generation is None or not self._is_current(self._streaming_generation):
            self._streaming_timer.stop()
            self._streaming_dirty = False
            return
        if not self._streaming_dirty or self._streaming_bubble is None:
            self._streaming_timer.stop()
            return
        self._streaming_dirty = False
        self._on_streaming_flush(self._streaming_text, self._streaming_bubble, True)
        self._on_scroll_to_bottom()

    # ── 响应处理 ───────────────────────────────────────────

    def _on_finished(self, generation: int, worker, response) -> None:
        if not self._is_current(generation, worker):
            self._forget_stopped_workers()
            return
        self._streaming_timer.stop()
        _finished_bubble = self._streaming_bubble
        if self._streaming_bubble:
            self._on_streaming_flush(self._streaming_text, self._streaming_bubble, False)
            self._streaming_bubble.set_text(self._streaming_text)
            self._streaming_bubble = None
        self._streaming_text = ""

        self._consecutive_errors = 0
        from transbridge.infra.llm_tool_calling import LlmToolProtocolError, LlmTurn
        from transbridge.smart_assistant.native_tools import turn_to_parsed_response
        from transbridge.smart_assistant.request_protocol import normalize_answer_turn

        turn = response if isinstance(response, LlmTurn) else LlmTurn(text=str(response or ""))
        try:
            turn = normalize_answer_turn(turn)
            binding = getattr(self, "request_binding", None)
            answers = getattr(binding, "answers", None)
            duplicate_of = answers.duplicate_of(turn) if answers is not None else ""
            message = {**turn.to_assistant_message(), "display_duplicate_of": duplicate_of} if duplicate_of else turn
            message_id = self._conversation.add_assistant_turn(message)
            parsed = turn_to_parsed_response(turn, request_stage=None if binding is None else binding.stage)
            record_reply(worker, turn, parsed, message_id, duplicate_of)
        except LlmToolProtocolError as exc:
            for_binding(getattr(self, "request_binding", None)).event("invalid_tool_call", executed=False)
            self._conversation.close_pending_tool_calls("模型返回了无效的工具调用组合。")
            if _finished_bubble is not None:
                self._on_remove_widget(_finished_bubble)
            self._on_error(generation, worker, f"无效的原生工具调用: {exc}")
            return

        set_property = getattr(_finished_bubble, "setProperty", None)
        if isinstance(message_id, str) and message_id and callable(set_property):
            set_property("message_id", message_id)

        steps = parsed.get("steps", [])
        if duplicate_of and _finished_bubble is not None:
            self._on_remove_widget(_finished_bubble)
            _finished_bubble = None
        if _finished_bubble is not None and turn.text and not steps:
            _finished_bubble.set_text(turn.text)

        # 工具调用的参数不显示在流式气泡中；tool-only 轮次删除空占位。
        if steps:
            if _finished_bubble is not None:
                self._on_remove_widget(_finished_bubble)
        elif binding is not None and (
            binding.stage == "routing" or parsed.get("control") not in {None, "report_answer_coverage"}
        ):
            # Routing prose is not an accepted reply; RESPOND is displayed after its durable commit.
            if _finished_bubble is not None:
                self._on_remove_widget(_finished_bubble)
        elif not turn.text and _finished_bubble is not None:
            self._on_remove_widget(_finished_bubble)
            if not turn.tool_calls and binding is None:
                self._on_system_message("模型未返回可显示内容，请重试。")

        # FR12 Story 02: 分发逻辑移交给 SessionController
        handled = binding is not None and binding.handle_response(parsed, turn)
        if not handled:
            self._on_response_parsed(parsed)
            if binding is not None:
                binding.after_business_response(parsed)

        if not steps:
            self._on_thinking_indicator_hide()
            self._on_end_conversation()

        # 清理 worker
        self._cleanup_worker(worker)

    def _on_error(self, generation: int, worker, msg: str) -> None:
        if not self._is_current(generation, worker):
            self._forget_stopped_workers()
            return
        self._streaming_timer.stop()
        self._streaming_text = ""
        self._streaming_dirty = False
        self._react_depth = 0
        self._consecutive_errors += 1

        reason = getattr(worker, "failure", Failure.UNKNOWN)
        logger.warning("Assistant model call failed (%s): %s", reason, self._sanitize_error_message(msg))
        self._on_thinking_indicator_hide()

        # 清理流式气泡
        if self._streaming_bubble:
            self._on_remove_widget(self._streaming_bubble)
            self._streaming_bubble = None

        self._cleanup_worker(worker)
        binding = getattr(self, "request_binding", None)
        # A worker belongs to a single generation. Cleanup invalidates all queued duplicates.
        retry = reason == Failure.NETWORK and self._consecutive_errors < 3
        message = failure_text(reason, fallback="未能完成这次回复，请稍后再试。")
        if reason == Failure.NETWORK and not retry:
            message += "请检查网络连接后再继续。"
        elif reason != Failure.NETWORK:
            self._consecutive_errors = 0
        if binding is not None and reason == Failure.MODEL and self.main_model is not None:
            from transbridge.config.model_presets import ModelPresetError

            binding.preparation_failed(ModelPresetError(message))
        elif binding is not None:
            binding.fail(message, retry=retry, reason=reason)
        elif retry:
            self._on_retry_offer(message)
        else:
            self._on_system_message(message)

    # ── 重试 ──────────────────────────────────────────────

    def retry(self) -> None:
        """网络错误后重试。"""
        if self._shutdown_complete:
            return
        binding = getattr(self, "request_binding", None)
        if binding is not None:
            binding.management.retry_failed_turn()
            return
        self.cancel_current_round()
        self.start_round()

    # ── 内部工具 ──────────────────────────────────────────

    def _cleanup_worker(self, worker=None) -> None:
        target = worker or self._worker
        if target is None:
            return
        target.on_chunk = None
        target.on_finished = None
        target.on_error = None
        target.on_token_usage = None
        if self._worker is target:
            self._worker = None
        self._forget_stopped_workers()

    def _forget_stopped_workers(self) -> None:
        self._workers = {worker for worker in self._workers if worker.is_alive()}

    def _is_current(self, generation: int, worker=None) -> bool:
        if self._shutdown_complete or self._active_generation != generation:
            return False
        return worker is None or self._worker is worker

    def _on_token_usage(
        self,
        generation: int,
        worker,
        model: str,
        input_tokens: int,
        output_tokens: int,
    ) -> None:
        if self._is_current(generation, worker) and self._obs_collector is not None:
            self._obs_collector.on_llm_tokens(model, input_tokens, output_tokens)

    @staticmethod
    def _sanitize_error_message(msg: str) -> str:
        """Redact provider diagnostics. Keep these out of the conversation."""
        from transbridge.application.security import SecretRedactor

        return SecretRedactor(redact_paths=True).redact_text(msg)

    def shutdown(self, *, wait: bool = True, timeout: float | None = 3.0) -> bool:
        """清理所有内部 Qt 资源：worker、信号桥、流式计时器。

        调用方应在持有方（如 ChatWidget）销毁前调用此方法，
        确保无父 QObject 被正确释放。
        """
        self._shutdown_complete = True
        self._generation += 1
        self._active_generation = None
        workers = set(self._workers)
        if self._worker is not None:
            workers.add(self._worker)
        for worker in workers:
            worker.cancel()
            self._cleanup_worker(worker)
        self._streaming_timer.stop()
        self._streaming_bubble = None
        self._streaming_text = ""
        self._streaming_dirty = False
        self._streaming_generation = None
        if wait:
            deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)
            for worker in workers:
                if worker is threading.current_thread() or not worker.is_alive():
                    continue
                remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
                worker.join(timeout=remaining)
        self._forget_stopped_workers()
        return not any(worker.is_alive() for worker in workers)

    # ── 状态访问 ──────────────────────────────────────────

    @property
    def react_depth(self) -> int:
        return self._react_depth

    @react_depth.setter
    def react_depth(self, value: int) -> None:
        self._react_depth = value

    @property
    def auto_mode(self) -> bool:
        return self._auto_mode

    @auto_mode.setter
    def auto_mode(self, value: bool) -> None:
        self._auto_mode = value

    def cancel_current_round(self) -> None:
        """中断当前流式输出，清理 worker 和流式状态。"""
        self._generation += 1
        self._active_generation = None
        try:
            self._streaming_timer.stop()
        except RuntimeError:
            pass
        worker = self._worker
        if worker is not None:
            if worker.is_alive():
                worker.cancel()
            self._cleanup_worker(worker)
        if self._streaming_bubble:
            self._on_remove_widget(self._streaming_bubble)
            self._streaming_bubble = None
        self._streaming_text = ""
        self._streaming_dirty = False
        self._streaming_generation = None

    def reset_state(self) -> None:
        """清空对话时重置状态。"""
        self.cancel_current_round()
        self._react_depth = 0
        self._consecutive_errors = 0
        self._streaming_text = ""
        self._streaming_dirty = False
        self._streaming_timer.stop()
        self._streaming_bubble = None
