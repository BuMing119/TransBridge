# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Connect task cancellation and index progress to a synchronous embedding provider."""

from __future__ import annotations

from collections.abc import Callable
import logging
from threading import Event, Thread
from typing import TYPE_CHECKING

from transbridge.application.translation.batch_execution import wait_until_runnable
from transbridge.infra.embedding_client.client import EmbeddingCancelledError

if TYPE_CHECKING:
    import numpy as np

    from transbridge.infra.embedding_client import EmbeddingClient

logger = logging.getLogger(__name__)
IndexProgress = Callable[[str, int, int, str], None]


class TermEmbedding:
    """Keep the caller's task signal for later searches as well as initial indexing."""

    def __init__(
        self,
        client: EmbeddingClient,
        *,
        stop_event: Event | None = None,
        pause_event: Event | None = None,
        progress: IndexProgress | None = None,
    ):
        self._client = client
        self._stop = stop_event
        self._pause = pause_event
        self._progress = progress

    def close(self) -> None:
        self._client.close()

    def encode(self, texts: list[str], *, stop_event: Event | None = None) -> np.ndarray:
        return self._run(texts, stop_event or self._stop, self._progress)

    def encode_query(self, texts: list[str]) -> np.ndarray:
        return self._run(texts, self._stop, None)

    def _run(self, texts: list[str], stop: Event | None, progress: IndexProgress | None) -> np.ndarray:
        def check_cancelled() -> None:
            if stop is not None and stop.is_set():
                raise EmbeddingCancelledError("Embedding encoding cancelled")

        def report(done: int, total: int) -> None:
            check_cancelled()
            if progress is not None:
                progress("vector_index", done, total, f"正在编码术语向量（{done}/{total}）")
            if not wait_until_runnable(self._pause, stop):
                raise EmbeddingCancelledError("Embedding encoding cancelled")

        report(0, len(texts))
        done = Event()
        cancel = getattr(self._client, "cancel", None)

        def watch_stop() -> None:
            while not done.wait(0.05):
                if stop.is_set():
                    try:
                        cancel()
                    except Exception as exc:
                        logger.warning("Could not interrupt the active embedding request (%s)", type(exc).__name__)
                    return

        monitor = None
        if stop is not None and callable(cancel):
            monitor = Thread(target=watch_stop, name="embedding-cancel-watch", daemon=True)
            monitor.start()
        try:
            check_cancelled()
            encode_batches = getattr(self._client, "encode_with_progress", None)
            if callable(encode_batches) and (stop is not None or self._pause is not None or progress is not None):
                vectors = encode_batches(texts, report)
            else:
                vectors = self._client.encode(texts)
                report(len(texts), len(texts))
        except EmbeddingCancelledError:
            raise
        except Exception as exc:
            if stop is not None and stop.is_set():
                raise EmbeddingCancelledError("Embedding encoding cancelled") from exc
            raise
        finally:
            done.set()
            if monitor is not None:
                monitor.join()
        check_cancelled()
        return vectors
