# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import logging
from urllib.parse import urlsplit, urlunsplit

import numpy as np

from transbridge.application.security.diagnostic_logging import client_diagnostic_redactor, credential_diagnostics

from .client import EmbeddingClient

logger = logging.getLogger(__package__)


class OpenAIEmbeddingClient(EmbeddingClient):
    """
    OpenAI 兼容 Embedding API 实现。

    支持：
    - OpenAI 官方：text-embedding-3-small, text-embedding-3-large, text-embedding-ada-002
    - DeepSeek：通过 base_url 指向 DeepSeek API
    - 阿里云通义：通过 base_url 指向阿里云 API
    - 其他 OpenAI 兼容服务
    """

    # 常用模型的维度
    MODEL_DIMENSIONS = {
        "text-embedding-3-small": 1536,
        "text-embedding-3-large": 3072,
        "text-embedding-ada-002": 1536,
        "text-embedding-v3": 1024,  # DeepSeek
    }

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = "https://api.openai.com/v1",
    ):
        self._api_key = api_key
        self._base_url = base_url
        self._model = model
        self._dimension = self.MODEL_DIMENSIONS.get(model, 0)
        self._available = False
        self._error_message: str | None = None
        self._init_client()

    @credential_diagnostics
    def _init_client(self) -> None:
        """初始化 OpenAI 客户端。"""
        if not self._api_key:
            self._error_message = "API key not configured"
            return

        try:
            from openai import OpenAI

            self._client = OpenAI(
                api_key=self._api_key,
                base_url=self._base_url,
            )
            self._available = True
            logger.info(f"Initialized OpenAI embedding client (model={self._model}, base_url={self._base_url})")
        except ImportError:
            self._error_message = "openai package not installed"
            logger.warning(self._error_message)
        except Exception as e:
            self._error_message = client_diagnostic_redactor(self).redact_text(
                f"Failed to initialize OpenAI client: {e}"
            )
            logger.error(self._error_message)

    @property
    def available(self) -> bool:
        return self._available

    @property
    def error_message(self) -> str | None:
        return self._error_message

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def index_identity(self) -> dict[str, object]:
        return {
            "backend": "openai-compatible",
            "base_url": _normalize_base_url_for_identity(self._base_url),
            "dimension": self.MODEL_DIMENSIONS.get(self._model, "dynamic"),
            "mode": "api",
            "model": self._model,
        }

    @credential_diagnostics
    def encode(self, texts: list[str]) -> np.ndarray:
        if not self._available:
            raise RuntimeError(f"Embedding client not available: {self._error_message}")

        try:
            # OpenAI API 单次请求限制，分批处理
            batch_size = 2048  # OpenAI 推荐的最大 batch size
            all_embeddings = []

            for i in range(0, len(texts), batch_size):
                batch = texts[i : i + batch_size]
                response = self._client.embeddings.create(
                    model=self._model,
                    input=batch,
                )
                batch_embeddings = [item.embedding for item in response.data]
                all_embeddings.extend(batch_embeddings)

            embeddings = np.array(all_embeddings).astype("float32")
            if embeddings.ndim == 2 and embeddings.shape[1] > 0:
                self._dimension = int(embeddings.shape[1])

            # 归一化（OpenAI embedding 不一定归一化）
            norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
            norms = np.where(norms == 0, 1, norms)  # 避免除零
            embeddings = embeddings / norms

            return embeddings

        except Exception as e:
            logger.error(f"OpenAI embedding API error: {e}")
            raise


def _normalize_base_url_for_identity(value: str) -> str:
    """Normalize an endpoint without retaining credentials, query strings, or fragments."""

    raw = str(value or "").strip()
    parsed = urlsplit(raw)
    if not parsed.scheme or not parsed.hostname:
        return raw.rstrip("/")
    host = parsed.hostname.casefold()
    if parsed.port is not None:
        host = f"{host}:{parsed.port}"
    return urlunsplit((parsed.scheme.casefold(), host, parsed.path.rstrip("/"), "", ""))
