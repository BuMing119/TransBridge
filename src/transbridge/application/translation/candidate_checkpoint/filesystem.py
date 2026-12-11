# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import hashlib
from pathlib import Path
import threading
from typing import TYPE_CHECKING

from transbridge.filesystem_paths import native_path

from ..workload_models import CandidateTranslation, TranslationBatchOutcome
from .checkpoint import TranslationCheckpoint

if TYPE_CHECKING:
    from ..candidate_checkpoint_store import CandidateBatchUpdate


class FilesystemTranslationCheckpointPort:
    """Durable journal storage with schema-1 snapshot compatibility.

    ``load`` still returns the public immutable snapshot. Legacy batch producers
    may use ``append_batch`` to avoid materializing that snapshot on every save.
    """

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)
        self._lock = threading.Lock()
        from ..candidate_checkpoint_store import CandidateCheckpointStore

        self._store = CandidateCheckpointStore(self._root, self._path)

    def load(self, run_id: str) -> TranslationCheckpoint | None:
        with self._lock:
            return self._store.load(run_id)

    def load_readonly(self, run_id: str) -> TranslationCheckpoint | None:
        """Validate persisted progress without changing the checkpoint directory."""
        with self._lock:
            return self._store.load_readonly(run_id)

    def save(self, checkpoint: TranslationCheckpoint | CandidateBatchUpdate) -> None:
        with self._lock:
            self._store.save(checkpoint)

    def append_batch(
        self,
        identity: TranslationCheckpoint,
        expected_revision: int,
        outcome: TranslationBatchOutcome,
        candidates: tuple[CandidateTranslation, ...],
    ) -> None:
        from ..candidate_checkpoint_store import CandidateBatchUpdate

        # Keep the ordinary save boundary observable to storage decorators and
        # fault injection; an update contains only the new durable batch.
        self.save(CandidateBatchUpdate(identity, expected_revision, outcome, candidates))

    def check_revision(self, run_id: str, expected_revision: int) -> None:
        with self._lock:
            self._store.check_revision(run_id, expected_revision)

    def _path(self, run_id: str) -> Path:
        digest = hashlib.sha256(run_id.encode("utf-8")).hexdigest()
        return native_path(self._root / f"translation-{digest}.json")
