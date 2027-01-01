# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Own the active semantic index, its scope identity and its publication lock."""

from __future__ import annotations

from contextlib import contextmanager
import logging
import os
from threading import Lock, RLock
from weakref import WeakValueDictionary

from .related_terms import hybrid_terms_by_original
from .term_validation import valid_term_pair
from .term_vector_manifest import vector_reuse_scope

logger = logging.getLogger(__name__)

_build_locks = WeakValueDictionary()
_guard = Lock()


@contextmanager
def _build_slot(esp_path, stop):
    """Only builders targeting the same on-disk index need to wait for each other."""
    stem = os.path.normcase(os.path.splitext(os.path.basename(esp_path))[0])
    with _guard:
        lock = _build_locks.setdefault(stem, Lock())
    while stop is None or not stop.is_set():
        if lock.acquire(timeout=0.05):
            try:
                yield stop is None or not stop.is_set()
            finally:
                lock.release()
            return
    yield False


class TermSemanticRetriever:
    def __init__(self, identity_for, entries_for, *, index=None, identity="legacy-global"):
        self._identity_for = identity_for
        self._entries_for = entries_for
        self._lock = RLock()
        self._index = index
        self._identity = identity
        self._stop = None
        self._esp_path = ""

    def close(self) -> None:
        with self._lock:
            previous, self._index = self._index, None
            self._identity = None
            if previous is not None:
                previous.close()

    def initialize(
        self, config, esp_path, entries, identity, *, stop_event=None, pause_event=None, progress=None
    ) -> tuple[str, int, str | None]:
        with self._lock:
            self.close()
            self._stop = stop_event
            self._esp_path = esp_path
            if self._cancelled():
                return "vector_index", 0, "已取消"
            if progress is not None:
                progress("vector_index", 0, 0, "正在准备术语向量索引")
            client = None
            try:
                from transbridge.infra.embedding_client import create_embedding_client

                from .term_embedding import TermEmbedding
                from .term_vector_index import TermVectorIndex

                client = create_embedding_client(config)
                if client.available:
                    self._index = TermVectorIndex(
                        esp_path,
                        embedding_client=client,
                        embedding=TermEmbedding(
                            client, stop_event=stop_event, pause_event=pause_event, progress=progress
                        ),
                        similarity_threshold=getattr(config, "semantic_similarity_threshold", 0.7),
                        top_k_per_entry=getattr(config, "semantic_top_k", 5),
                        bm25_weight=getattr(config, "bm25_weight", 0.5),
                    )
                    if self._build_locked(entries, identity, force=False):
                        if progress is not None:
                            progress("vector_index", len(entries), len(entries), "术语向量索引已就绪")
                        return "vector_index", len(entries), None
                    if not entries and not self._cancelled():
                        return "vector_index", 0, None
                    error = self._index.init_error
                else:
                    error = client.error_message
            except ImportError as exc:
                error = f"Missing dependency: {exc}"
            except OSError as exc:
                error = f"Could not prepare vector index ({type(exc).__name__})"
            finally:
                # The index owns the provider only after construction succeeds.
                if client is not None and self._index is None:
                    client.close()
            if self._cancelled():
                self.close()
                logger.info("Vector index initialization cancelled")
                return "vector_index", 0, "已取消"
            logger.warning("Vector index unavailable: %s", error)
            return "vector_index", 0, error

    def _cancelled(self) -> bool:
        return self._stop is not None and self._stop.is_set()

    def _build_locked(self, entries, identity, *, force: bool) -> bool:
        self._identity = None
        with _build_slot(self._esp_path, self._stop) as acquired:
            if not acquired:
                return False
            if not self._index.build_index(
                entries,
                force=force,
                snapshot_identity=None if identity == "legacy-global" else identity,
                stop_event=self._stop,
            ):
                if not entries:
                    # Remember an empty scope separately from a provider failure.
                    # A different plugin or a new pool revision can have terms.
                    self._identity = identity
                return False
            if self._cancelled():
                return False
        self._identity = identity
        return True

    def rebuild(self, context) -> bool:
        with self._lock:
            if self._index is None or self._cancelled():
                return False
            identity = self._identity_for(context)
            return self._build_locked(self._entries_for(context), identity, force=True)

    def _ready_locked(self, context) -> bool:
        if self._index is None or self._cancelled() or self._identity is None:
            return False
        identity = self._identity_for(context)
        if self._identity == identity:
            return self._index.available
        changed_scope = vector_reuse_scope(self._identity) != vector_reuse_scope(identity)
        return self._build_locked(self._entries_for(context), identity, force=changed_scope)

    def match_by_original(self, texts, top_k, *, context) -> dict[str, dict[str, str]]:
        with self._lock:
            if not self._ready_locked(context):
                return {}
            batches = self._index.search_batch(list(dict.fromkeys(texts)), top_k=top_k)
            matched = {}
            for original, rows in batches.items():
                for row in rows:
                    if valid_term_pair(row.term, row.translation):
                        matched.setdefault(original, {}).setdefault(row.term, row.translation)
            return matched

    def match(self, texts, top_k, *, context) -> dict[str, str]:
        matched = {}
        for terms in self.match_by_original(texts, top_k, context=context).values():
            for term, translation in terms.items():
                matched.setdefault(term, translation)
        return matched

    def hybrid(self, originals, substring_matches) -> dict[str, dict[str, str]]:
        with self._lock:
            if not self._ready_locked(None):
                return {}
            return hybrid_terms_by_original(self._index, originals, substring_matches)
