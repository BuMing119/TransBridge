# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Own a transport only for the lifetime of a single provider operation."""

from threading import Event

from transbridge.infra.limited_llm_client import LimitedLLMClient


class MainModelClient:
    def __init__(self, config, budget, account_id):
        self.model = config.model
        self._config = config
        self._budget = budget
        self._account_id = account_id
        self._cancelled = Event()
        self._active = None

    def chat(self, messages, max_tokens=0):
        """Repair prompts use the native path with a fresh permit per attempt."""
        return self.chat_stream_with_tools(messages, max_tokens, (), lambda _text: None, purpose="repair").text

    def chat_stream_with_tools(self, messages, max_tokens, tools, chunk_callback, **options):
        from transbridge.infra.llm_client import create_llm_client

        provider = create_llm_client(self._config)
        try:
            self._active = LimitedLLMClient(
                provider, self._budget, cancel_event=self._cancelled, lane_key=self._account_id
            )
            return self._active.chat_stream_with_tools(messages, max_tokens, tools, chunk_callback, **options)
        finally:
            self._active = None
            close = getattr(provider, "close", None)
            if close is not None:
                close()

    def cancel(self):
        self._cancelled.set()
        client = self._active
        if client:
            client.cancel()
