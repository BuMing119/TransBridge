# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read and write the matching FAISS index and its terminology manifest."""

import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory

from .term_vector_build import VectorRows, check_cancelled
from .term_vector_manifest import create_index_metadata, validate_index_metadata

logger = logging.getLogger(__name__)


def load_index(index_path, meta_path, *, faiss, client, term_hash, entries):
    """Keep the original complete-cache API for callers without a source scope."""
    candidate = load_candidate(
        index_path,
        meta_path,
        faiss=faiss,
        client=client,
        term_hash=term_hash,
        forms={text: (term, translation) for text, term, translation in entries},
        scope=None,
    )
    if candidate is None:
        return None
    return candidate.index, candidate.terms, candidate.active, candidate.inactive


def load_candidate(index_path, meta_path, *, faiss, client, term_hash, forms, scope) -> VectorRows | None:
    with open(meta_path, encoding="utf-8") as file:
        manifest = json.load(file)
    valid, reason, dimension = validate_index_metadata(
        manifest, expected_term_hash=term_hash, client=client, scope=scope, allow_incremental=True
    )
    if not valid:
        logger.info("%s, need to rebuild vector index", reason)
        return None

    rows = manifest["terms"]
    if not isinstance(rows, list) or not all(
        isinstance(row, dict) and all(isinstance(row.get(key), str) for key in ("text", "term", "translation"))
        for row in rows
    ):
        logger.info("Invalid persisted term rows")
        return None
    index = faiss.read_index(index_path)
    if not isinstance(index, faiss.IndexFlatIP) or index.d != dimension or index.ntotal != len(rows):
        logger.info("Persisted vector index dimension or row count differs from the manifest")
        return None
    # V2 manifests include every physical row, including retired revisions.
    # Reconstruct the latest matching row for each currently requested form.
    active = {
        row["text"]: i for i, row in enumerate(rows) if forms.get(row["text"]) == (row["term"], row["translation"])
    }
    if manifest["hash"] == term_hash and active.keys() != forms.keys():
        logger.info("Persisted vector rows do not cover the current terminology")
        return None
    return VectorRows(index, rows, active, manifest["hash"])


def save_index(index_path, meta_path, *, faiss, client, term_hash, rows, index, scope=None, stop_event=None):
    manifest = create_index_metadata(term_hash=term_hash, client=client, dimension=index.d, terms=rows, scope=scope)
    target = Path(index_path)
    metadata = Path(meta_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".term-index-", dir=target.parent) as temp:
        vectors = Path(temp) / "terms.faiss"
        staged = Path(temp) / "terms.json"
        faiss.write_index(index, str(vectors))
        check_cancelled(stop_event)
        with staged.open("w", encoding="utf-8") as file:
            json.dump(manifest, file, ensure_ascii=False, indent=2)

        # Keep the previous pair untouched until both staged files are complete.
        # The manifest is the commit marker. No reader should see new vectors
        # paired with the previous generation's same-sized list of rows.
        check_cancelled(stop_event)
        old_metadata = Path(temp) / "old.json"
        old_vectors = Path(temp) / "old.faiss"
        if metadata.exists():
            metadata.replace(old_metadata)
        try:
            if target.exists():
                target.replace(old_vectors)
            vectors.replace(target)
            staged.replace(metadata)
        except OSError:
            if old_vectors.exists():
                old_vectors.replace(target)
            elif not vectors.exists():
                target.unlink(missing_ok=True)
            if old_metadata.exists():
                old_metadata.replace(metadata)
            raise
