# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Own the active semantic index, its scope identity and its publication lock."""

from __future__ import annotations

import logging
from threading import RLock

from .related_terms import hybrid_terms_by_original
from .term_validation import valid_term_pair

logger = logging.getLogger(__name__)


class TermSemanticRetriever:
    def __init__(self, identity_for, entries_for, *, index=None, identity="legacy-global"):
        self._identity_for = identity_for
        self._entries_for = entries_for
        self._lock = RLock()
        self._index = index
        self._identity = identity

    def initialize(self, config, esp_path, entries, identity, *, stop_event=None) -> tuple[str, int, str | None]:
        with self._lock:
            if stop_event is not None and stop_event.is_set():
                self._identity = None
                return "vector_index", 0, "已取消"
            try:
                from transbridge.infra.embedding_client import create_embedding_client

                from .term_vector_index import TermVectorIndex

                client = create_embedding_client(config)
                if client.available:
                    candidate = TermVectorIndex(
                        esp_path,
                        embedding_client=client,
                        similarity_threshold=getattr(config, "semantic_similarity_threshold", 0.7),
                        top_k_per_entry=getattr(config, "semantic_top_k", 5),
                        bm25_weight=getattr(config, "bm25_weight", 0.5),
                    )
                    if candidate.build_index(
                        entries,
                        snapshot_identity=None if identity == "legacy-global" else identity,
                        stop_event=stop_event,
                    ):
                        self._index, self._identity = candidate, identity
                        return "vector_index", len(entries), None
                    error = candidate.init_error
                    # Preserve explicit rebuild support after an unsuccessful initial build.
                    self._index = candidate
                else:
                    error = client.error_message
                    self._index = None
            except ImportError as exc:
                error = f"Missing dependency: {exc}"
                self._index = None
            self._identity = None
            if stop_event is not None and stop_event.is_set():
                logger.info("Vector index initialization cancelled")
                return "vector_index", 0, "已取消"
            logger.warning("Vector index unavailable: %s", error)
            return "vector_index", 0, error

    def _rebuild_locked(self, context, identity) -> bool:
        # A failed or interrupted build may already have changed the backend.
        self._identity = None
        if not self._index.build_index(
            self._entries_for(context), force=True, snapshot_identity=None if identity == "legacy-global" else identity
        ):
            return False
        self._identity = identity
        return True

    def rebuild(self, context) -> bool:
        with self._lock:
            return self._index is not None and self._rebuild_locked(context, self._identity_for(context))

    def _ready_locked(self, context) -> bool:
        if self._index is None or not self._index.available:
            return False
        identity = self._identity_for(context)
        return self._identity == identity or self._rebuild_locked(context, identity)

    def match(self, texts, top_k, *, context) -> dict[str, str]:
        with self._lock:
            if not self._ready_locked(context):
                return {}
            batches = self._index.search_batch(texts, top_k=top_k)
            matched = {}
            for rows in batches.values():
                for row in rows:
                    if valid_term_pair(row.term, row.translation):
                        matched.setdefault(row.term, row.translation)
            return matched

    def hybrid(self, originals, substring_matches) -> dict[str, dict[str, str]]:
        with self._lock:
            if not self._ready_locked(None):
                return {}
            return hybrid_terms_by_original(self._index, originals, substring_matches)
