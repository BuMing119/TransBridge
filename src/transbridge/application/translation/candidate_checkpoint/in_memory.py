# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import threading

from .checkpoint import TranslationCheckpoint


class InMemoryTranslationCheckpointPort:
    def __init__(self) -> None:
        self._records: dict[str, TranslationCheckpoint] = {}
        self._lock = threading.Lock()

    def load(self, run_id: str) -> TranslationCheckpoint | None:
        with self._lock:
            return self._records.get(run_id)

    def save(self, checkpoint: TranslationCheckpoint) -> None:
        with self._lock:
            current = self._records.get(checkpoint.run_id)
            if current is not None and checkpoint.revision <= current.revision:
                raise ValueError("translation checkpoint revision did not advance")
            self._records[checkpoint.run_id] = checkpoint
