# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Drive a single conversation round and request persistence of its result."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class ConversationBinding:
    """Coordinates one LLM round without owning controller or domain state."""

    def __init__(
        self,
        *,
        controller,
        task_binding,
        session_binding,
        system_message,
        observability_visible,
        response_failed=None,
    ) -> None:
        self._controller = controller
        self._task_binding = task_binding
        self._session_binding = session_binding
        self._system_message = system_message
        self._response_failed = response_failed or system_message
        self._observability_visible = observability_visible
        self._closed = False

    def start_round(self, text: str) -> None:
        if self._closed:
            return
        self._task_binding().start()
        controller = self._controller()
        controller.handle_round_interrupted()
        controller.handle_user_message(text)

    def handle_response(self, parsed: dict) -> None:
        if self._closed:
            return
        try:
            self._controller().handle_llm_response(parsed)
        except Exception as error:
            from transbridge.application.security import diagnostic_exception_text

            logger.error("Could not apply assistant response: %s", diagnostic_exception_text(error))
            self._controller().handle_round_interrupted()
            self._response_failed("未能处理这项操作，请核对工程和操作记录。")
            return
        try:
            self._session_binding().auto_save(parsed)
        except Exception:
            logger.error("SessionBinding.auto_save 异常", exc_info=True)

    def handle_token_stats(self, stats) -> None:
        if self._closed:
            return
        if self._observability_visible() and hasattr(stats, "input_tokens"):
            self._system_message(f"Token: 输入 {stats.input_tokens} / 输出 {stats.output_tokens}")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
