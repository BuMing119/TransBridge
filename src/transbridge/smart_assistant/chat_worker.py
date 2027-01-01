# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
import logging
import time

from transbridge.application.assistant_feedback import Failure, classify_failure
from transbridge.application.assistant_requests.local_history import TurnTrace
from transbridge.application.security.diagnostic_logging import protect_client_credentials
from transbridge.smart_assistant.llm_turn_runner import TurnCancelled, run_turn
from transbridge.smart_assistant.workers.async_worker import AsyncWorker

logger = logging.getLogger(__name__)


class ChatWorker(AsyncWorker):
    """后台线程：调用 LLM 流式 API，通过回调通知。

    Phase 2: 从 QThread+pyqtSignal 迁移到 AsyncWorker(threading.Thread)+回调。
    调用方通过 on_chunk/on_finished/on_error/on_token_usage 属性注册回调，
    需自行保证跨线程 Qt GUI 安全（使用 QTimer.singleShot 桥接）。
    """

    def __init__(
        self, llm_client, messages: list[dict], max_tokens: int | None = None, tools=None, *, purpose="execution"
    ):
        super().__init__(daemon=True)
        self._client = llm_client
        self._messages = messages
        self._max_tokens = max_tokens
        self._tools = tools
        self._purpose = purpose
        self.failure = Failure.UNKNOWN
        self.trace = TurnTrace()

    def run(self) -> None:
        try:
            full_text = ""
            chunk_buffer: list[str] = []
            last_chunk_time = time.monotonic()

            def _chunk_cb(chunk: str) -> None:
                nonlocal full_text, last_chunk_time
                full_text += chunk
                chunk_buffer.append(chunk)
                now = time.monotonic()
                # Flush every 50ms or every 20 tokens to reduce cross-thread signal pressure
                if len(chunk_buffer) >= 20 or (now - last_chunk_time) >= 0.05:
                    if self.on_chunk:
                        self.on_chunk("".join(chunk_buffer))
                    chunk_buffer.clear()
                    last_chunk_time = now

            if self.trace.group is not None:
                protect_client_credentials(self._client, self.trace.group.protect_credentials)
            with self.trace.bind(phase="model"):
                finished_value = run_turn(
                    self._client,
                    self._messages,
                    max_tokens=self._max_tokens,
                    tools=self._tools,
                    purpose=self._purpose,
                    cancelled=self.is_cancelled,
                    on_chunk=_chunk_cb,
                    on_usage=self.on_usage,
                )
            # Flush remaining buffered chunks at end of stream
            if chunk_buffer and self.on_chunk:
                self.on_chunk("".join(chunk_buffer))
                chunk_buffer.clear()
            if not self._cancelled.is_set():
                # MA7: 发射 token 统计（近似估算）
                try:
                    input_chars = sum(len(str(m.get("content", ""))) for m in self._messages)
                    estimated_input = max(1, input_chars // 3)
                    estimated_output = max(1, len(full_text) // 3)
                    model = getattr(self._client, "model", getattr(self._client, "_model", "unknown"))
                    if self.on_token_usage and self.on_usage is None:
                        self.on_token_usage(model, estimated_input, estimated_output)
                except Exception:
                    logger.debug("Token stats estimation failed", exc_info=True)
                if self.on_finished:
                    self.on_finished(finished_value)
        except TurnCancelled:
            self.trace.event("turn_cancelled")
            return
        except Exception as exc:
            self.trace.event("turn_cancelled" if self.is_cancelled() else "turn_failed", error=type(exc).__name__)
            if not self._cancelled.is_set() and self.on_error:
                from transbridge.application.security import diagnostic_exception_text

                self.failure = classify_failure(exc)
                self.on_error(diagnostic_exception_text(exc))

    def cancel(self) -> None:
        super().cancel()
        if self._client:
            try:
                self._client.cancel()
            except Exception:
                logger.debug("Failed to cancel underlying client", exc_info=True)
