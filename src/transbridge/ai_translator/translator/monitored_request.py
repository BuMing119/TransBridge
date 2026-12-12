# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Own a translation request until callbacks drain and its request budget is released."""

from __future__ import annotations

from collections.abc import Callable
import threading
from typing import TYPE_CHECKING

from transbridge.application.translation.ai_request_budget import AiRequestCancelledError
from transbridge.application.translation.batch_execution import wait_until_runnable

if TYPE_CHECKING:
    from transbridge.infra.llm_client import LLMClient


class TranslationRequestStopped(BaseException):
    """停止时中断当前 API 调用所用的控制流异常。"""


def monitored_chat(
    client: LLMClient,
    messages: list[dict] | None,
    max_tokens: int,
    pause_event: threading.Event | None,
    stop_event: threading.Event | None,
    chunk_callback: Callable[[str], None] | None = None,
    messages_factory: Callable[[], list[dict]] | None = None,
) -> str:
    """暂停阻止新调用；已发送的调用继续等待，仅停止任务时取消请求。
    chunk_callback: 非 None 时启用流式调用，每收到一个文本块即回调。
    """
    if not wait_until_runnable(pause_event, stop_event):
        raise TranslationRequestStopped()
    result_holder: list = [None]
    error_holder: list = [None]
    done = threading.Event()

    def _call():
        try:
            if messages_factory is not None and chunk_callback is not None:
                prepared = getattr(client, "chat_stream_prepared", None)
                if callable(prepared):
                    result_holder[0] = prepared(messages_factory, max_tokens, chunk_callback)
                else:
                    result_holder[0] = client.chat_stream(messages_factory(), max_tokens, chunk_callback)
            elif messages_factory is not None:
                prepared = getattr(client, "chat_prepared", None)
                if callable(prepared):
                    result_holder[0] = prepared(messages_factory, max_tokens)
                else:
                    result_holder[0] = client.chat(messages_factory(), max_tokens)
            elif chunk_callback is not None:
                result_holder[0] = client.chat_stream(messages or [], max_tokens, chunk_callback)
            else:
                result_holder[0] = client.chat(messages or [], max_tokens)
        except Exception as e:
            error_holder[0] = e
        finally:
            done.set()

    t = threading.Thread(target=_call, daemon=True)
    t.start()

    while not done.wait(timeout=0.05):
        if stop_event is not None and stop_event.is_set():
            try:
                client.cancel()
            finally:
                # Provider cancellation can return before the request exits.
                # Keep its owner alive until callbacks and budget leases drain.
                t.join()
            raise TranslationRequestStopped() from error_holder[0]

    t.join()
    error = error_holder[0]
    # The limiter can observe stop during retrieval or admission before our next poll.
    if isinstance(error, AiRequestCancelledError) and stop_event is not None and stop_event.is_set():
        raise TranslationRequestStopped() from error
    if error is not None:
        raise error
    return result_holder[0]
