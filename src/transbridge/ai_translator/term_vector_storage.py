# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read and write the matching FAISS index and its terminology manifest."""

import json
import logging
import os

from .term_vector_manifest import create_index_metadata, validate_index_metadata

logger = logging.getLogger(__name__)


def load_index(index_path, meta_path, *, faiss, client, term_hash, entries):
    with open(meta_path, encoding="utf-8") as file:
        manifest = json.load(file)
    valid, reason, dimension = validate_index_metadata(manifest, expected_term_hash=term_hash, client=client)
    if not valid:
        logger.info("%s, need to rebuild vector index", reason)
        return None

    index = faiss.read_index(index_path)
    rows = manifest["terms"]
    if index.d != dimension or index.ntotal != len(rows):
        logger.info("Persisted vector index dimension or row count differs from the manifest")
        return None
    # V2 manifests include every physical row, including retired revisions.
    # Reconstruct the latest matching row for each currently requested form.
    expected = {text: (term, translation) for text, term, translation in entries}
    active = {
        row["text"]: i for i, row in enumerate(rows) if expected.get(row["text"]) == (row["term"], row["translation"])
    }
    if active.keys() != expected.keys():
        logger.info("Persisted vector rows do not cover the current terminology")
        return None
    return index, rows, active, set(range(len(rows))).difference(active.values())


def save_index(index_path, meta_path, *, faiss, client, term_hash, rows, index):
    os.makedirs(os.path.dirname(index_path), exist_ok=True)
    faiss.write_index(index, index_path)
    manifest = create_index_metadata(term_hash=term_hash, client=client, dimension=index.d, terms=rows)
    with open(meta_path, "w", encoding="utf-8") as file:
        json.dump(manifest, file, ensure_ascii=False, indent=2)
