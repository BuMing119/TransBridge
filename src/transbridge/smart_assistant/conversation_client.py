# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reuse the assistant client while its transport settings still match."""

from transbridge.infra.llm_request_config import resolve_anthropic_endpoint
from transbridge.smart_assistant.service_readiness import service_availability


class ConversationClientCache:
    def __init__(self) -> None:
        self._connection = None
        self._client = None

    def for_config(self, config):
        if not service_availability(config).ready:
            self._connection = self._client = None
            return None

        from transbridge.infra.llm_client import create_llm_client

        base_url = resolve_anthropic_endpoint(config.base_url) if config.provider == "anthropic" else config.base_url
        connection = (config.provider, base_url, config.model, config.api_key, getattr(config, "llm_max_retries", None))
        if self._client is None or self._connection != connection:
            self._client = create_llm_client(config)
            self._connection = connection
        return self._client
