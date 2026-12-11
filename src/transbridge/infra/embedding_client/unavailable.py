# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import numpy as np

from .client import EmbeddingClient


class UnavailableEmbeddingClient(EmbeddingClient):
    """Non-loading client used for disabled or invalid configurations."""

    def __init__(self, reason: str) -> None:
        self._reason = reason

    def encode(self, texts: list[str]) -> np.ndarray:
        del texts
        raise RuntimeError(self._reason)

    @property
    def dimension(self) -> int:
        return 0

    @property
    def available(self) -> bool:
        return False

    @property
    def error_message(self) -> str | None:
        return self._reason
