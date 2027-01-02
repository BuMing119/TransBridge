# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import logging

from transbridge.application.io.identity import EntryRevision
from transbridge.ui.workers import ApiWorker

from ..start_center_directory import StartCenterDirectorySnapshot, progress_error_message, read_start_center_directory

logger = logging.getLogger(__package__)


def _read_ai_model_name() -> str:
    try:
        from transbridge.config.llm import LLMConfig, workflow_config

        return str(workflow_config(LLMConfig.load_from_file()).model or "").strip()
    except Exception:
        logger.warning("Unable to read the workflow model for the file desk", exc_info=True)
        return ""


def _read_file_desk_snapshot(use_cases, context, collection) -> tuple[StartCenterDirectorySnapshot, str]:
    snapshot = read_start_center_directory(use_cases, context, collection)
    return snapshot, _read_ai_model_name()


class FileDeskSnapshotLoader:
    """Coalesce background progress, catalog, and AI-model lookups for the file desk."""

    def __init__(self, on_snapshot, *, is_closing) -> None:
        self._on_snapshot = on_snapshot
        self._is_closing = is_closing
        self._worker: ApiWorker | None = None
        self._pending = None
        self._closed = False

    def request(self, revision: int, use_cases, context, collection, source_revision: EntryRevision | None) -> None:
        if self._closed or self._is_closing():
            return
        self._pending = revision, use_cases, context, collection, source_revision
        self._start_pending()

    def invalidate(self) -> None:
        self._pending = None

    def close(self, timeout_ms: int = 5000) -> None:
        self._closed = True
        self._pending = None
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.wait(timeout_ms)
        self._worker = None

    def _start_pending(self) -> None:
        if self._closed or self._worker is not None or self._pending is None or self._is_closing():
            return
        revision, use_cases, context, collection, source_revision = self._pending
        self._pending = None
        try:
            worker = ApiWorker(_read_file_desk_snapshot, use_cases, context, collection, route_http_errors=False)
            self._worker = worker
            worker.result.connect(lambda value: self._deliver(revision, value, collection, source_revision))
            worker.exception.connect(lambda error: self._failed(revision, collection, source_revision, error))
            worker.finished.connect(self._finished)
            worker.start()
        except Exception as error:
            self._worker = None
            logger.exception("Failed to start the file-desk snapshot loader")
            self._failed(revision, collection, source_revision, error)

    def _deliver(self, revision: int, value, collection=None, source_revision=None) -> None:
        if not self._closed and not self._is_closing():
            snapshot, ai_model = value
            self._on_snapshot(revision, snapshot, ai_model, collection, source_revision)

    def _failed(self, revision: int, collection, source_revision: EntryRevision | None, error: Exception) -> None:
        if not self._closed and not self._is_closing():
            self._on_snapshot(revision, None, "", collection, source_revision, progress_error_message(error))

    def _finished(self) -> None:
        self._worker = None
        if not self._closed and not self._is_closing():
            self._start_pending()
