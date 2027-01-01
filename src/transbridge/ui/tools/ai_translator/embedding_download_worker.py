# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Cancellable worker for one local embedding model download."""

import logging
from pathlib import Path
from threading import Event
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal


class EmbeddingDownloadWorker(QThread):
    """Run one store download without blocking the GUI thread."""

    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)
    progress_changed = pyqtSignal(int, int, str)

    def __init__(self, store: Any, model_id: str) -> None:
        super().__init__()
        self._store = store
        self._model_id = model_id
        self._cancelled = Event()

    def cancel(self) -> None:
        self._cancelled.set()

    @property
    def cancel_requested(self) -> bool:
        return self._cancelled.is_set()

    def _report_progress(self, current: int, total: int | None = None, message: str = "") -> None:
        """Accept the store's percentage callback and legacy current/total callbacks."""

        if total is None:
            self.progress_changed.emit(int(current), 100, str(message))
            return
        self.progress_changed.emit(int(current), int(total), str(message))

    def run(self) -> None:
        try:
            path = self._store.download(
                self._model_id,
                progress=self._report_progress,
                cancelled=self._cancelled.is_set,
            )
        except Exception as exc:
            if not self.cancel_requested:
                logging.getLogger(__name__).exception("Could not download embedding model")
            self.failed.emit(str(exc))
            return
        self.succeeded.emit(Path(path))
