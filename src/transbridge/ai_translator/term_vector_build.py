# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prepare a private FAISS candidate before publishing searchable terminology."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from transbridge.infra.embedding_client.client import EmbeddingCancelledError

if TYPE_CHECKING:
    from threading import Event

    from .term_embedding import TermEmbedding
    from .term_formats import TermEntry

type TermForms = dict[str, tuple[str, str]]


def unique_forms(terms: list[TermEntry]) -> TermForms:
    """Keep the original precedence of the first term or variant claiming a text."""
    forms = {}
    for entry in terms:
        pair = entry.term, entry.translation
        forms.setdefault(entry.term, pair)
        for variant in entry.variants:
            if variant:
                forms.setdefault(variant, pair)
    return forms


def check_cancelled(stop_event: Event | None) -> None:
    if stop_event is not None and stop_event.is_set():
        raise EmbeddingCancelledError("Embedding encoding cancelled")


@dataclass(frozen=True, slots=True)
class VectorRows:
    """Keep vector positions, lexical metadata and the active projection together."""

    index: Any
    terms: list[dict[str, str]]
    active: dict[str, int]
    term_hash: str

    def matching(self, forms: TermForms) -> dict[str, int]:
        return {
            text: row
            for text, row in self.active.items()
            if forms.get(text) == (self.terms[row]["term"], self.terms[row]["translation"])
        }

    @property
    def inactive(self) -> set[int]:
        return set(range(len(self.terms))).difference(self.active.values())


def _encode(embedding: TermEmbedding, texts: list[str], stop_event: Event | None) -> np.ndarray:
    check_cancelled(stop_event)
    vectors = embedding.encode(texts, stop_event=stop_event)
    check_cancelled(stop_event)
    if vectors.ndim != 2 or len(vectors) != len(texts) or not vectors.shape[1] or not np.isfinite(vectors).all():
        raise ValueError("Invalid embedding matrix")
    return vectors


def prepare_index(
    forms: TermForms,
    term_hash: str,
    *,
    previous: VectorRows | None,
    faiss,
    embedding: TermEmbedding,
    stop_event: Event | None,
    rebuild_threshold: float,
) -> VectorRows:
    """Encode only missing forms. Never mutate the last committed in-memory index."""
    retained = previous.matching(forms) if previous else {}
    missing = [text for text in forms if text not in retained]
    check_cancelled(stop_event)
    vectors = _encode(embedding, missing, stop_event) if missing else None
    if previous and retained and vectors is not None and vectors.shape[1] != previous.index.d:
        # A custom model can reveal a new dimension only on the first successful
        # response. Keep that batch and refresh just the now-incompatible rows.
        refreshed = _encode(embedding, list(retained), stop_event)
        if refreshed.shape[1] != vectors.shape[1]:
            raise ValueError("Embedding dimension changed during index update")
        vectors = np.concatenate((vectors, refreshed))
        missing.extend(retained)
        retained = {}

    if not previous or not retained:
        if vectors is None:
            raise ValueError("Cannot build a vector index without term forms")
        index = faiss.IndexFlatIP(vectors.shape[1])
        rows = []
    else:
        rows = previous.terms.copy()
        retired = len(rows) - len(retained)
        compact = retired / (len(rows) + len(missing)) > rebuild_threshold
        index = faiss.clone_index(previous.index) if compact or missing else previous.index
        if compact:
            # Removing retired rows from IndexFlatIP shifts remaining IDs in order.
            removed = set(range(len(rows))).difference(retained.values())
            if index.remove_ids(np.array(sorted(removed), dtype=np.int64)) != retired:
                raise ValueError("FAISS failed to remove all retired terms")
            rows = [row for i, row in enumerate(rows) if i not in removed]
            retained = {row["text"]: i for i, row in enumerate(rows)}

    check_cancelled(stop_event)
    if vectors is not None:
        index.add(vectors)
        for text in missing:
            term, translation = forms[text]
            retained[text] = len(rows)
            rows.append({"text": text, "term": term, "translation": translation})
    return VectorRows(index, rows, retained, term_hash)
