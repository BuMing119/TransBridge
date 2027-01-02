# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
LLM 客户端抽象层。

提供：
- LLMClient (ABC)
- OpenAICompatibleClient
- AnthropicClient
- CodexClient (text only)
- create_llm_client() 工厂函数
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from transbridge.infra.anthropic_client import AnthropicClient as AnthropicClient
from transbridge.infra.llm_transport import DEFAULT_MAX_RETRIES, LLMClient as LLMClient
from transbridge.infra.openai_client import OpenAICompatibleClient as OpenAICompatibleClient

if TYPE_CHECKING:
    from transbridge.paratranz.config_manager import LLMConfig


def create_llm_client(config: LLMConfig) -> LLMClient:
    """工厂函数，按 provider 返回对应实现。"""
    if config.provider == "codex":
        from transbridge.infra.codex_app_server import CodexClient

        return CodexClient(model=config.model)
    max_retries = getattr(config, "llm_max_retries", DEFAULT_MAX_RETRIES)
    if config.provider == "anthropic":
        return AnthropicClient(
            api_key=config.api_key,
            model=config.model,
            max_retries=max_retries,
            base_url=getattr(config, "base_url", None),
        )
    # 默认 openai_compatible
    return OpenAICompatibleClient(
        api_key=config.api_key,
        base_url=config.base_url,
        model=config.model,
        max_retries=max_retries,
    )
