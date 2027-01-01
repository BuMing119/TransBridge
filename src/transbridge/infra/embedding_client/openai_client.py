# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
import logging
import threading
from urllib.parse import urlsplit, urlunsplit

import httpx
import numpy as np

from transbridge.application.security.diagnostic_logging import client_diagnostic_redactor, credential_diagnostics

from .client import EmbeddingCancelledError, EmbeddingClient
from .retry import plan_retry

logger = logging.getLogger(__package__)

DEFAULT_EMBEDDING_BATCH_SIZE = 64
DEFAULT_EMBEDDING_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
DEFAULT_EMBEDDING_MAX_RETRIES = 2
_MAX_BATCH_REDUCTIONS = 2


def _close_http(client: httpx.Client | None) -> None:
    if client is not None:
        try:
            client.close()
        except Exception as exc:
            logger.warning("Could not close embedding transport (%s)", type(exc).__name__)


def _normalized_batch(data: list, *, count: int, dimension: int) -> np.ndarray:
    if not isinstance(data, list):
        raise ValueError("Missing or invalid embedding data")
    if len(data) != count:
        raise ValueError(f"Expected {count} embeddings, received {len(data)}")
    indices = [getattr(item, "index", None) for item in data]
    # Some compatible endpoints omit all indices and return vectors in request order.
    if any(index is not None for index in indices):
        if not all(type(index) is int for index in indices) or sorted(indices) != list(range(count)):
            raise ValueError("Embedding response indices do not match the input batch")
        data = sorted(data, key=lambda item: item.index)
    try:
        with np.errstate(over="raise", invalid="raise"):
            vectors = np.asarray([item.embedding for item in data], dtype=np.float32)
    except (AttributeError, TypeError, ValueError, OverflowError, FloatingPointError) as exc:
        raise ValueError("Invalid embedding vectors") from exc
    if vectors.ndim != 2 or not vectors.shape[1] or (dimension and vectors.shape[1] != dimension):
        raise ValueError("Invalid or inconsistent embedding dimensions")
    if not np.isfinite(vectors).all():
        raise ValueError("Embedding vectors contain non-finite values")
    norms = np.linalg.norm(vectors.astype(np.float64), axis=1, keepdims=True)
    np.divide(vectors, norms, out=vectors, where=norms != 0)
    return vectors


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
        *,
        batch_size: int = DEFAULT_EMBEDDING_BATCH_SIZE,
        max_retries: int = DEFAULT_EMBEDDING_MAX_RETRIES,
        timeout: float | httpx.Timeout | None = None,
    ):
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")
        if max_retries < 0:
            raise ValueError("max_retries must not be negative")
        self._api_key = api_key
        self._base_url = base_url
        self._model = model
        self._batch_size = int(batch_size)
        self._max_retries = int(max_retries)
        self._timeout = DEFAULT_EMBEDDING_TIMEOUT if timeout is None else timeout
        self._dimension = self.MODEL_DIMENSIONS.get(model, 0)
        self._available = False
        self._error_message: str | None = None
        self._lock = threading.Lock()
        self._closed = False
        self._cancel_event = threading.Event()
        self._http_client: httpx.Client | None = None
        self._client = None
        self._init_client()

    def _create_http_client(self) -> httpx.Client:
        return httpx.Client(timeout=self._timeout, follow_redirects=True)

    @credential_diagnostics
    def _init_client(self) -> None:
        """初始化 OpenAI 客户端。"""
        if not self._api_key:
            self._error_message = "API key not configured"
            return

        http_client: httpx.Client | None = None
        try:
            from openai import OpenAI

            http_client = self._create_http_client()
            self._client = OpenAI(
                api_key=self._api_key,
                base_url=self._base_url,
                http_client=http_client,
                timeout=self._timeout,
                max_retries=0,
            )
        except ImportError:
            self._error_message = "openai package not installed"
        except Exception as e:
            self._error_message = client_diagnostic_redactor(self).redact_text(
                f"Failed to initialize OpenAI client: {e}"
            )
        else:
            self._http_client = http_client
            self._available = True
            self._error_message = None
            return
        _close_http(http_client)
        self._available = False
        logger.error(self._error_message)

    def cancel(self) -> None:
        """Interrupt current calls. Recreate the transport only when another call needs it."""
        self._interrupt(close=False)

    def close(self) -> None:
        """Close the active HTTP transport and wake any retry backoff wait."""
        self._interrupt(close=True)

    def _interrupt(self, *, close: bool) -> None:
        with self._lock:
            if self._closed:
                return
            self._cancel_event.set()
            if close:
                self._closed = True
                self._available = False
                self._error_message = "Embedding client is closed"
            else:
                self._cancel_event = threading.Event()
            old_http = self._http_client
            self._http_client = None
            self._client = None
        _close_http(old_http)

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

    def encode(self, texts: list[str]) -> np.ndarray:
        return self.encode_with_progress(texts, None)

    @credential_diagnostics
    def encode_with_progress(self, texts: list[str], progress: Callable[[int, int], None] | None) -> np.ndarray:
        """Report completed input rows, including rows from successful reduced batches."""
        with self._lock:
            if self._available and self._client is None and texts:
                self._init_client()
            if not self._available:
                raise RuntimeError(f"Embedding client not available: {self._error_message}")
            if not texts:
                return np.empty((0, self._dimension), dtype="float32")
            client = self._client
            cancel_event = self._cancel_event
            dimension = self._dimension

        result = None
        offset = attempt = reductions = 0
        size = self._batch_size
        while offset < len(texts):
            if cancel_event.is_set():
                raise EmbeddingCancelledError("Embedding request cancelled")
            batch = texts[offset : offset + size]
            try:
                response = client.embeddings.create(model=self._model, input=batch)
            except Exception as exc:
                if cancel_event.is_set():
                    raise EmbeddingCancelledError("Embedding request cancelled") from exc
                if attempt >= self._max_retries:
                    raise
                retry = plan_retry(
                    exc, attempt=attempt, batch_size=len(batch), allow_split=reductions < _MAX_BATCH_REDUCTIONS
                )
                if retry is None:
                    raise
                # A smaller retry consumes the same budget as a normal retry. Only
                # completed rows advance the cursor and reset the attempt counter.
                attempt += 1
                if retry.batch_size < len(batch):
                    reductions += 1
                    size = retry.batch_size
                logger.info(
                    "Retrying embedding request (%s/%s) with %s rows in %.2fs after %s",
                    attempt,
                    self._max_retries,
                    retry.batch_size,
                    retry.delay,
                    type(exc).__name__,
                )
                if cancel_event.wait(retry.delay):
                    raise EmbeddingCancelledError("Embedding request cancelled") from exc
                continue

            if cancel_event.is_set():
                raise EmbeddingCancelledError("Embedding request cancelled")
            vectors = _normalized_batch(getattr(response, "data", None), count=len(batch), dimension=dimension)
            if result is None:
                dimension = vectors.shape[1]
                result = np.empty((len(texts), dimension), dtype=np.float32)
            result[offset : offset + len(batch)] = vectors
            offset += len(batch)
            attempt = 0
            if progress is not None:
                progress(offset, len(texts))

        with self._lock:
            if cancel_event.is_set():
                raise EmbeddingCancelledError("Embedding request cancelled")
            if self._dimension and dimension != self._dimension:
                raise ValueError("Embedding dimension changed during encoding")
            self._dimension = dimension
        return result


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
