# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Select the embedding provider without loading inactive backends."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .client import EmbeddingClient
from .local import LocalSentenceTransformerClient
from .openai_client import OpenAIEmbeddingClient
from .unavailable import UnavailableEmbeddingClient

if TYPE_CHECKING:
    from transbridge.paratranz.config_manager import LLMConfig


def create_embedding_client(config: LLMConfig) -> EmbeddingClient:
    """
    工厂函数，按配置创建 EmbeddingClient 实例。

    本地模式只使用已安装的模型，API 模式使用独立的服务配置。
    禁用或不可识别的配置返回不可用的客户端。

    Args:
        config: LLMConfig 实例

    Returns:
        EmbeddingClient 实例（可能 available=False）
    """
    emb = config.embedding  # EmbeddingConfig 子对象
    mode = str(getattr(emb, "mode", "disabled") or "disabled").strip().casefold()
    provider = str(getattr(emb, "provider", "") or "").strip().casefold()

    if mode == "local":
        local_path = ""
        managed_identity = None
        model_id = str(getattr(emb, "local_model_id", "") or "").strip()
        if model_id:
            from transbridge.infra.embedding_model_store import EmbeddingModelStore

            try:
                store = EmbeddingModelStore()
                installed_path = store.installed_path(model_id)
                managed_identity = store.model_identity(model_id) if installed_path is not None else None
            except (KeyError, OSError, ValueError):
                installed_path = None
            if installed_path is not None:
                local_path = str(installed_path)
        if managed_identity is not None:
            return LocalSentenceTransformerClient(model_name=local_path, model_identity=managed_identity)
        return LocalSentenceTransformerClient(model_name=local_path)

    if mode == "api" and provider in ("openai", "custom", "api"):
        return OpenAIEmbeddingClient(
            api_key=emb.api_key,
            base_url=emb.base_url,
            model=emb.model,
        )

    reason = (
        "Embedding is disabled" if mode == "disabled" else f"Unsupported embedding mode/provider: {mode}/{provider}"
    )
    return UnavailableEmbeddingClient(reason)
