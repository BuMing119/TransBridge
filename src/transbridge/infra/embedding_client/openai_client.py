# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import logging
import threading
from urllib.parse import urlsplit, urlunsplit

import httpx
import numpy as np

from transbridge.application.security.diagnostic_logging import client_diagnostic_redactor, credential_diagnostics

from .client import EmbeddingCancelledError, EmbeddingClient

logger = logging.getLogger(__package__)

DEFAULT_EMBEDDING_BATCH_SIZE = 64
DEFAULT_EMBEDDING_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
DEFAULT_EMBEDDING_MAX_RETRIES = 2
_MAX_RETRY_BACKOFF_SECONDS = 4.0


def _is_retryable_error(exc: Exception) -> bool:
    try:
        import openai
    except ImportError:
        openai = None
    if openai is not None:
        if isinstance(exc, (openai.APIConnectionError, openai.APITimeoutError)):
            return True
        if isinstance(exc, openai.APIStatusError):
            status = getattr(exc, "status_code", 0) or 0
            return status == 429 or status >= 500
    return isinstance(exc, (httpx.TimeoutException, httpx.TransportError))


def _ordered_embeddings(data: list) -> list:
    if data and all(isinstance(getattr(item, "index", None), int) for item in data):
        data = sorted(data, key=lambda item: item.index)
    return [item.embedding for item in data]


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
        self._generation = 0
        self._closed = False
        self._cancel_event = threading.Event()
        self._http_client: httpx.Client | None = None
        self._client = None
        self._init_client()

    def _create_http_client(self) -> httpx.Client:
        return httpx.Client(timeout=self._timeout)

    def _make_client(self, openai_cls, http_client: httpx.Client):
        # Retries are managed in _encode_batch so cancel() aborts backoff immediately.
        return openai_cls(
            api_key=self._api_key,
            base_url=self._base_url,
            http_client=http_client,
            max_retries=0,
        )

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
            client = self._make_client(OpenAI, http_client)
            with self._lock:
                self._http_client = http_client
                self._client = client
                self._closed = False
                self._available = True
            logger.info(f"Initialized OpenAI embedding client (model={self._model}, base_url={self._base_url})")
        except ImportError:
            if http_client is not None:
                http_client.close()
            self._error_message = "openai package not installed"
            logger.warning(self._error_message)
        except Exception as e:
            if http_client is not None:
                try:
                    http_client.close()
                except Exception:
                    pass
            self._error_message = client_diagnostic_redactor(self).redact_text(
                f"Failed to initialize OpenAI client: {e}"
            )
            logger.error(self._error_message)

    def _is_cancelled(self, generation: int, cancel_event: threading.Event) -> bool:
        if cancel_event.is_set():
            return True
        with self._lock:
            return self._generation != generation or self._closed

    def cancel(self) -> None:
        """Abort in-flight embedding requests and replace the HTTP transport for later calls."""
        old_cancel: threading.Event
        old_http: httpx.Client | None
        with self._lock:
            self._generation += 1
            old_cancel = self._cancel_event
            old_http = self._http_client
            self._cancel_event = threading.Event()
            if self._available and not self._closed:
                try:
                    from openai import OpenAI

                    new_http = self._create_http_client()
                    try:
                        self._client = self._make_client(OpenAI, new_http)
                    except Exception:
                        new_http.close()
                        self._http_client = None
                        self._client = None
                        raise
                    self._http_client = new_http
                except Exception:
                    logger.warning("Could not rebuild embedding transport after cancel", exc_info=True)
                    self._http_client = None
                    self._client = None
            else:
                self._http_client = None
                self._client = None
        old_cancel.set()
        if old_http is not None:
            try:
                old_http.close()
            except Exception:
                logger.warning("Could not close cancelled embedding transport", exc_info=True)

    def close(self) -> None:
        """Close the active HTTP transport and wake any retry backoff wait."""
        with self._lock:
            self._closed = True
            self._generation += 1
            old_cancel = self._cancel_event
            old_http = self._http_client
            self._http_client = None
            self._client = None
        old_cancel.set()
        if old_http is not None:
            try:
                old_http.close()
            except Exception:
                logger.warning("Could not close embedding transport", exc_info=True)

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

    def _encode_batch(
        self,
        client,
        batch: list[str],
        *,
        generation: int,
        cancel_event: threading.Event,
    ) -> list:
        for attempt in range(self._max_retries + 1):
            if self._is_cancelled(generation, cancel_event):
                raise EmbeddingCancelledError("Embedding request cancelled")
            try:
                response = client.embeddings.create(
                    model=self._model,
                    input=batch,
                )
            except Exception as exc:
                if self._is_cancelled(generation, cancel_event):
                    raise EmbeddingCancelledError("Embedding request cancelled") from exc
                if attempt >= self._max_retries or not _is_retryable_error(exc):
                    raise
                delay = min(0.5 * (2**attempt), _MAX_RETRY_BACKOFF_SECONDS)
                logger.info(
                    "Retrying embedding request (%s/%s) in %.2fs after %s",
                    attempt + 1,
                    self._max_retries,
                    delay,
                    type(exc).__name__,
                )
                if cancel_event.wait(delay) or self._is_cancelled(generation, cancel_event):
                    raise EmbeddingCancelledError("Embedding request cancelled") from exc
                continue
            if self._is_cancelled(generation, cancel_event):
                raise EmbeddingCancelledError("Embedding request cancelled")
            return _ordered_embeddings(list(response.data))
        raise RuntimeError("Embedding retry loop exited unexpectedly")

    @credential_diagnostics
    def encode(self, texts: list[str]) -> np.ndarray:
        if not self._available:
            raise RuntimeError(f"Embedding client not available: {self._error_message}")
        if not texts:
            return np.empty((0, self._dimension), dtype="float32")

        with self._lock:
            if self._closed or self._client is None:
                raise RuntimeError("Embedding client is closed")
            generation = self._generation
            cancel_event = self._cancel_event
            client = self._client

        try:
            all_embeddings = []

            for i in range(0, len(texts), self._batch_size):
                batch = texts[i : i + self._batch_size]
                all_embeddings.extend(
                    self._encode_batch(client, batch, generation=generation, cancel_event=cancel_event)
                )

            embeddings = np.array(all_embeddings).astype("float32")
            if embeddings.ndim == 2 and embeddings.shape[1] > 0:
                self._dimension = int(embeddings.shape[1])

            # 归一化（OpenAI embedding 不一定归一化）
            norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
            norms = np.where(norms == 0, 1, norms)  # 避免除零
            embeddings = embeddings / norms

            return embeddings

        except EmbeddingCancelledError:
            logger.info("OpenAI embedding request cancelled")
            raise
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
