# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Version writes shared by terminology publication transactions."""

from __future__ import annotations

import sqlite3

from transbridge.application.terminology.models import TerminologyVersion

from .codec import dumps


def version_key_for(variant_id: str, version_id: str) -> str:
    return f"{len(variant_id)}:{variant_id}{version_id}"


def insert_version(connection: sqlite3.Connection, version_key: str, version: TerminologyVersion) -> None:
    parent_key = (
        None
        if version.parent_version_id is None
        else version_key_for(version.ref.variant_id, version.parent_version_id)
    )
    connection.execute(
        "INSERT INTO versions(version_key, version_id, project_id, variant_id, content_digest, "
        "parent_version_key, build_key, published_at, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            version_key,
            version.ref.version_id,
            version.ref.project_id,
            version.ref.variant_id,
            version.ref.content_digest,
            parent_key,
            version.build_ref.build_key,
            version.published_at,
            dumps(version),
        ),
    )
    connection.executemany(
        "INSERT INTO version_terms(version_key, stable_id, payload_json) VALUES (?, ?, ?)",
        ((version_key, term.term_id, dumps(term)) for term in version.decisions),
    )


def insert_canonical_diff(connection: sqlite3.Connection, version_key: str, version: TerminologyVersion) -> None:
    connection.execute(
        "INSERT INTO canonical_diffs(version_key, content_digest, payload_json) VALUES (?, ?, ?)",
        (version_key, version.canonical_diff.content_digest, dumps(version.canonical_diff)),
    )


def set_effective_version(connection: sqlite3.Connection, version_key: str, version: TerminologyVersion) -> None:
    connection.execute(
        "INSERT INTO effective_versions(project_id, variant_id, version_key) VALUES (?, ?, ?) "
        "ON CONFLICT(project_id, variant_id) DO UPDATE SET version_key=excluded.version_key",
        (version.ref.project_id, version.ref.variant_id, version_key),
    )
