# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Versioned, secret-free manifest helpers for persisted term vector indexes."""

from __future__ import annotations

import hashlib
import json
import os
from typing import Protocol

INDEX_METADATA_SCHEMA = 2

type VectorScope = tuple[str, str | None]


def vector_reuse_scope(identity: str | None) -> str | None:
    """Keep the source and project/plugin boundary stable as the shared pool grows."""
    if identity:
        scope, _, revision = identity.rpartition(":")
        if ":shared:" in scope and revision.isdecimal():
            return scope
    return identity


def vector_scope(esp_path: str, snapshot_identity: str | None) -> VectorScope:
    return os.path.normcase(os.path.abspath(esp_path)), vector_reuse_scope(snapshot_identity)


class EmbeddingIdentitySource(Protocol):
    @property
    def dimension(self) -> int: ...


def embedding_fingerprint(client: EmbeddingIdentitySource, *, scope: VectorScope | None = None) -> str:
    identity = getattr(client, "index_identity", None)
    if callable(identity):
        identity = identity()
    if not isinstance(identity, dict):
        identity = {
            "backend": f"{type(client).__module__}.{type(client).__qualname__}",
            "dimension": client.dimension,
        }
    if scope is not None:
        # Bind the existing fingerprint without writing paths or project IDs into the manifest.
        identity = {"embedding": identity, "scope": scope}
    payload = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def create_index_metadata(
    *,
    term_hash: str,
    client: EmbeddingIdentitySource,
    dimension: int,
    terms: list[dict],
    scope: VectorScope | None = None,
) -> dict[str, object]:
    return {
        "schema_version": INDEX_METADATA_SCHEMA,
        "hash": term_hash,
        "embedding_fingerprint": embedding_fingerprint(client, scope=scope),
        "source_bound": scope is not None,
        "dimension": int(dimension),
        "terms": terms,
    }


def validate_index_metadata(
    metadata: dict,
    *,
    expected_term_hash: str,
    client: EmbeddingIdentitySource,
    scope: VectorScope | None = None,
    allow_incremental: bool = False,
) -> tuple[bool, str, int]:
    if metadata.get("schema_version") != INDEX_METADATA_SCHEMA:
        return False, "Vector index metadata is legacy or unsupported", 0
    # Older v2 caches can still be opened for exact hits. Never use them as a
    # partial base, as the source/snapshot cannot be checked independently.
    bound = metadata.get("source_bound") is True
    term_hash = metadata.get("hash")
    if not isinstance(term_hash, str) or not term_hash:
        return False, "Missing term identity", 0
    if term_hash != expected_term_hash and not (allow_incremental and bound and scope is not None):
        return False, "Term content changed", 0
    if metadata.get("embedding_fingerprint") != embedding_fingerprint(client, scope=scope if bound else None):
        return False, "Embedding configuration changed", 0

    expected_dimension = metadata.get("dimension")
    if type(expected_dimension) is not int or expected_dimension <= 0:
        return False, "Invalid embedding dimension", 0
    client_dimension = int(client.dimension or 0)
    if client_dimension > 0 and expected_dimension != client_dimension:
        return False, "Embedding dimension changed", expected_dimension
    return True, "", expected_dimension


__all__ = [
    "INDEX_METADATA_SCHEMA",
    "VectorScope",
    "create_index_metadata",
    "embedding_fingerprint",
    "validate_index_metadata",
    "vector_reuse_scope",
    "vector_scope",
]
