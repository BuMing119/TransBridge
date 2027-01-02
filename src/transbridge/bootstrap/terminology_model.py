# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Capture the selected text service once before an explicit terminology request."""

from transbridge.config.llm import LLMConfig, workflow_config
from transbridge.infra.llm_request_config import resolve_anthropic_endpoint


def prepare_terminology_model(config_loader, *, purpose: str) -> LLMConfig:
    config = workflow_config((config_loader or LLMConfig.load_from_file)())
    if config.provider != "codex" and (not config.model.strip() or not config.api_key.strip()):
        raise ValueError(f"{purpose}需要模型名称和 API 密钥，请在设置 → AI 服务中配置。")
    if config.provider == "anthropic":
        config.base_url = resolve_anthropic_endpoint(config.base_url)
    if (
        type(config.max_concurrent) is not int
        or config.max_concurrent < 1
        or type(config.max_tokens_per_batch) is not int
        or config.max_tokens_per_batch < 1
        or type(config.max_output_tokens) is not int
        or config.max_output_tokens < 0
        or type(config.llm_max_retries) is not int
        or config.llm_max_retries < 0
    ):
        raise ValueError("请检查 AI 服务中的并发数、输入/输出 Token 上限和重试次数。")
    return config
