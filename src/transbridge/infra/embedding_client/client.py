# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np


class EmbeddingCancelledError(RuntimeError):
    """Raised when an in-flight embedding operation is cancelled."""


class EmbeddingClient(ABC):
    """Embedding 客户端抽象基类。"""

    @abstractmethod
    def encode(self, texts: list[str]) -> np.ndarray:
        """
        编码文本列表，返回归一化的 embedding 矩阵。

        Args:
            texts: 待编码的文本列表

        Returns:
            np.ndarray: shape=(len(texts), dimension), dtype=float32, 已归一化
        """

    def cancel(self) -> None:
        """Interrupt any in-flight embedding request when supported by the backend."""

    def close(self) -> None:
        """Release resources held by the embedding client."""

    @property
    @abstractmethod
    def dimension(self) -> int:
        """返回 embedding 向量维度。"""

    @property
    def available(self) -> bool:
        """客户端是否可用。"""
        return True

    @property
    def error_message(self) -> str | None:
        """初始化失败时的错误信息。"""
        return None

    @property
    def index_identity(self) -> dict[str, object]:
        """Return a stable, secret-free identity for persisted vector indexes."""

        return {
            "backend": f"{type(self).__module__}.{type(self).__qualname__}",
            "dimension": self.dimension,
        }
