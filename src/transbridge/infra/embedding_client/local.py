# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
import logging
import os

import numpy as np

from .client import EmbeddingClient

logger = logging.getLogger(__package__)


class LocalSentenceTransformerClient(EmbeddingClient):
    """
    本地 sentence-transformers 模型实现。

    可选依赖：sentence-transformers。未安装时 available=False。
    """

    def __init__(
        self,
        model_name: str = "",
        models_dir: str | None = None,
        *,
        model_identity: dict[str, object] | None = None,
    ):
        self._model_name = model_name
        self._models_dir = models_dir  # 自定义本地模型目录，None 时使用默认路径
        self._managed_identity = dict(model_identity or {})
        self._model = None
        self._dimension = 0
        self._available = False
        self._error_message: str | None = None
        self._load_model()

    def _resolve_model_path(self) -> str | None:
        """Resolve only an already-installed local model; never trigger a remote download."""

        requested = self._model_name.strip()
        if not requested:
            return None
        candidates = [requested]
        if self._models_dir:
            candidates.append(os.path.join(self._models_dir, requested))
        else:
            # Compatibility for installations created by the legacy implicit downloader.
            from transbridge.config.paths import get_data_dir

            candidates.append(os.path.join(get_data_dir(), "models", requested))
        for candidate in candidates:
            if os.path.isdir(candidate):
                return os.path.abspath(candidate)
        return None

    def _load_model(self) -> None:
        """延迟加载模型。"""
        model_path = self._resolve_model_path()
        if model_path is None:
            self._error_message = "No installed local embedding model is selected"
            logger.info(self._error_message)
            return
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError:
            self._error_message = "sentence-transformers not installed"
            logger.warning(self._error_message)
            return

        try:
            self._model = SentenceTransformer(model_path, local_files_only=True)
            # 获取维度（通过编码一个测试字符串）
            test_embedding = self._model.encode(["test"])
            self._dimension = test_embedding.shape[1]
            self._available = True
            logger.info(f"Loaded local embedding model '{model_path}' (dim={self._dimension})")
        except Exception as e:
            self._error_message = f"Failed to load embedding model '{model_path}': {e}"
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
        identity = {
            "backend": "sentence-transformers",
            "dimension": self.dimension,
            "mode": "local",
            "model": os.path.normcase(os.path.abspath(self._model_name)) if self._model_name else "",
            "models_dir": os.path.normcase(os.path.abspath(self._models_dir)) if self._models_dir else "",
        }
        identity.update(self._managed_identity)
        return identity

    def encode(self, texts: list[str]) -> np.ndarray:
        if not self._available or self._model is None:
            raise RuntimeError(f"Embedding client not available: {self._error_message}")

        embeddings = self._model.encode(
            texts,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return np.array(embeddings).astype("float32")

    def encode_with_progress(self, texts: list[str], progress: Callable[[int, int], None]) -> np.ndarray:
        """Return to the task between local inference batches so cancellation can be observed."""
        if not texts:
            return np.empty((0, self.dimension), dtype="float32")
        chunks = []
        for offset in range(0, len(texts), 32):
            batch = texts[offset : offset + 32]
            chunks.append(self.encode(batch))
            progress(offset + len(batch), len(texts))
        return np.concatenate(chunks)
