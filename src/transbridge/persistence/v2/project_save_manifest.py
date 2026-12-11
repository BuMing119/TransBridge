# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Encoding and verification for the versioned project save recovery manifest."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from typing import Any

from .ids import EntityKind, ProjectId, ProjectRef, VariantId, VariantRef
from .migration import migrate_to_current
from .models import SCHEMA_VERSION, LoadedRecord, ProjectDto, VariantDto
from .schema import parse_json_bytes, serialize_document, validate_v2, version_of
from .validated_reads import decode_validated_read

_JOURNAL_SCHEMA_VERSION = 2
_JOURNAL_KEYS = frozenset("schema_version transaction_id project_id variant_id project variant manifest_digest".split())
_RECORD_KEYS = frozenset(
    "identity project_id previous_bytes_base64 previous_digest previous_revision "
    "target target_digest target_revision".split()
)


def build_manifest(
    transaction_id: str,
    project: dict[str, object],
    variant: dict[str, object],
) -> dict[str, object]:
    document = {
        "schema_version": _JOURNAL_SCHEMA_VERSION,
        "transaction_id": transaction_id,
        "project_id": project["identity"],
        "variant_id": variant["identity"],
        "project": project,
        "variant": variant,
    }
    document["manifest_digest"] = _manifest_digest(document)
    return document


def journal_record(
    ref: ProjectRef | VariantRef,
    previous: LoadedRecord,
    previous_bytes: bytes,
    target: ProjectDto | VariantDto,
    *,
    repository: object,
) -> dict[str, object]:
    if hashlib.sha256(previous_bytes).hexdigest() != previous.source_hash:
        raise ValueError("journal preimage bytes do not match their loaded digest")
    previous_value = decode_validated_read(repository, ref, previous_bytes, validate=validate_v2).value
    target_document = target.envelope.to_dict()
    if isinstance(ref, ProjectRef) and version_of(target_document) < SCHEMA_VERSION:
        target_document = migrate_to_current(target_document, ref).document
    validated_target = decode_validated_read(
        repository, ref, serialize_document(target_document), validate=validate_v2, reuse_unchanged=True
    ).value
    normalized_target = validated_target.envelope.to_dict()
    previous_revision = previous_value.envelope.revision
    target_revision = validated_target.envelope.revision
    if target_revision <= previous_revision:
        raise ValueError("journal target revision must advance its preimage revision")
    return {
        "identity": ref.identity.value,
        "project_id": None if isinstance(ref, ProjectRef) else ref.project_id.value,
        "previous_bytes_base64": base64.b64encode(previous_bytes).decode("ascii"),
        "previous_digest": previous.source_hash,
        "previous_revision": previous_revision,
        "target": normalized_target,
        "target_digest": hashlib.sha256(serialize_document(normalized_target)).hexdigest(),
        "target_revision": target_revision,
    }


def parse_manifest(raw: bytes, path: str, projects: object, variants: object) -> dict[str, Any]:
    document = json.loads(raw)
    if not isinstance(document, dict) or set(document) != _JOURNAL_KEYS:
        raise ValueError("journal manifest shape is invalid")
    if document["schema_version"] != _JOURNAL_SCHEMA_VERSION:
        raise ValueError("journal manifest schema is unsupported")
    transaction_id = document["transaction_id"]
    if not isinstance(transaction_id, str) or not transaction_id.strip() or len(transaction_id) > 256:
        raise ValueError("journal transaction identity is invalid")
    if os.path.basename(path) != journal_filename(transaction_id):
        raise ValueError("journal filename does not match its transaction identity")
    manifest_digest = document["manifest_digest"]
    if not _is_sha256(manifest_digest) or _manifest_digest(document) != manifest_digest:
        raise ValueError("journal manifest digest does not match")
    project = _parse_journal_record(document["project"], entity_type=EntityKind.PROJECT, repository=projects)
    variant = _parse_journal_record(document["variant"], entity_type=EntityKind.VARIANT, repository=variants)
    if document["project_id"] != project["ref"].identity.value:
        raise ValueError("journal Project identity does not match its record")
    if document["variant_id"] != variant["ref"].identity.value:
        raise ValueError("journal Variant identity does not match its record")
    if variant["ref"].project_id != project["ref"].identity:
        raise ValueError("journal Variant does not belong to its Project")
    return {
        "transaction_id": transaction_id,
        "project": project,
        "variant": variant,
    }


def _parse_journal_record(data: object, *, entity_type: EntityKind, repository: object) -> dict[str, Any]:
    if not isinstance(data, dict) or set(data) != _RECORD_KEYS:
        raise ValueError("journal record shape is invalid")
    identity = data["identity"]
    if not isinstance(identity, str):
        raise ValueError("journal record identity is invalid")
    project_id = data["project_id"]
    if entity_type is EntityKind.PROJECT:
        if project_id is not None:
            raise ValueError("journal Project record cannot have a parent Project")
        ref: ProjectRef | VariantRef = ProjectRef(ProjectId(identity))
    else:
        if not isinstance(project_id, str):
            raise ValueError("journal Variant Project identity is invalid")
        ref = VariantRef(VariantId(identity), ProjectId(project_id))
    encoded = data["previous_bytes_base64"]
    if not isinstance(encoded, str):
        raise ValueError("journal preimage encoding is invalid")
    previous_bytes = base64.b64decode(encoded.encode("ascii"), validate=True)
    previous_digest = data["previous_digest"]
    target_digest = data["target_digest"]
    if not _is_sha256(previous_digest) or hashlib.sha256(previous_bytes).hexdigest() != previous_digest:
        raise ValueError("journal preimage digest does not match")
    if not _is_sha256(target_digest):
        raise ValueError("journal target digest is invalid")
    previous_document = parse_json_bytes(previous_bytes)
    if version_of(previous_document) != SCHEMA_VERSION:
        raise ValueError("journal preimage schema is not current")
    previous = decode_validated_read(repository, ref, previous_bytes, validate=validate_v2).value
    target_document = data["target"]
    if not isinstance(target_document, dict):
        raise ValueError("journal target must be an object")
    target = decode_validated_read(repository, ref, serialize_document(target_document), validate=validate_v2).value
    if hashlib.sha256(serialize_document(target_document)).hexdigest() != target_digest:
        raise ValueError("journal target digest does not match")
    previous_revision = data["previous_revision"]
    target_revision = data["target_revision"]
    if previous_revision != previous.envelope.revision or target_revision != target.envelope.revision:
        raise ValueError("journal record revisions do not match their documents")
    if not isinstance(previous_revision, int) or isinstance(previous_revision, bool):
        raise ValueError("journal preimage revision is invalid")
    if (
        not isinstance(target_revision, int)
        or isinstance(target_revision, bool)
        or target_revision <= previous_revision
    ):
        raise ValueError("journal target revision does not advance its preimage")
    return {
        "ref": ref,
        "previous": previous,
        "previous_bytes": previous_bytes,
        "previous_digest": previous_digest,
        "previous_revision": previous_revision,
        "target": target,
        "target_digest": target_digest,
        "target_revision": target_revision,
    }


def _manifest_digest(document: dict[str, object]) -> str:
    unsigned = {key: value for key, value in document.items() if key != "manifest_digest"}
    payload = json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def journal_filename(transaction_id: str) -> str:
    return f"{hashlib.sha256(transaction_id.encode()).hexdigest()}.json"


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(character in "0123456789abcdef" for character in value)
