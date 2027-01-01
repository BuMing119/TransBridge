# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Strict JSON and semantic validation for persistence V2."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
import json
from typing import Any
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator

from transbridge.application.projects.source_registry import SourceRegistrySnapshot

from .ids import EntityKind, EntityRef, OpaqueId
from .models import (
    SCHEMA_VERSION as SCHEMA_VERSION,
    PersistenceDto,
    ProjectDto,
    SchemaEnvelope,
    SchemaValidationError,
    SessionDto,
    VariantDto,
)
from .schema_execution import local_schema_validator, schema_execution
from .schema_versions import schema_version_for
from .variant_validation import variant_validation_view

_COMMON_PROPERTIES = {
    "entity_type": {"type": "string"},
    "id": {"type": "string", "minLength": 1, "maxLength": 64},
    "revision": {"type": "integer", "minimum": 0},
}

_SOURCE_REGISTRATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": [
        "source_id",
        "enabled",
        "format_id",
        "kind",
        "bilingual_capability",
        "format_options",
        "content_state",
    ],
    "properties": {
        "source_id": {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"},
        "enabled": {"type": "boolean"},
        "format_id": {"type": "string", "minLength": 1},
        "location": {"type": ["string", "null"]},
        "kind": {"enum": ["plugin", "translation", "localized_strings", "bilingual", "other"]},
        "bilingual_capability": {"enum": ["none", "self_contained", "requires_relation"]},
        "fingerprint": {"type": ["string", "null"], "pattern": "^[0-9a-f]{64}$"},
        "source_artifact_id": {"type": ["string", "null"], "pattern": "^[0-9a-f]{64}$"},
        "content_state": {"enum": ["captured", "missing"]},
        "display_name": {"type": ["string", "null"], "minLength": 1},
        "plugin_scope": {"type": ["string", "null"], "minLength": 1},
        "format_options": {"type": "object"},
        "legacy": {"type": "object"},
    },
    "additionalProperties": False,
    "allOf": [
        {
            "if": {"properties": {"content_state": {"const": "captured"}}},
            "then": {"required": ["source_artifact_id"], "properties": {"source_artifact_id": {"type": "string"}}},
            "else": {"properties": {"source_artifact_id": {"type": "null"}}},
        }
    ],
}

_SOURCE_RELATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": [
        "relation_id",
        "kind",
        "from_source_id",
        "to_source_id",
        "alignment_policy",
        "alignment_version",
    ],
    "properties": {
        "relation_id": {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"},
        "kind": {"enum": ["translation_for", "localized_member_of"]},
        "from_source_id": {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"},
        "to_source_id": {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"},
        "alignment_policy": {"type": "string", "minLength": 1},
        "alignment_version": {"type": "string", "minLength": 1},
        "folded_into_baseline": {"type": "boolean"},
    },
    "additionalProperties": False,
}

_DATA_SCHEMAS: dict[EntityKind, dict[str, Any]] = {
    EntityKind.PROJECT: {
        "type": "object",
        "required": ["name", "sources", "variant_ids", "active_variant_id"],
        "properties": {
            "name": {"type": "string", "minLength": 1},
            "sources": {"type": "array", "items": _SOURCE_REGISTRATION_SCHEMA},
            "source_relations": {"type": "array", "items": _SOURCE_RELATION_SCHEMA},
            "source_registry_diagnostics": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["code", "source_id"],
                    "properties": {
                        "code": {"type": "string", "minLength": 1},
                        "source_id": {"type": "string"},
                    },
                    "additionalProperties": False,
                },
            },
            "variant_ids": {
                "type": "array",
                "items": {"type": "string", "minLength": 1, "maxLength": 64},
                "uniqueItems": True,
            },
            "active_variant_id": {"type": ["string", "null"]},
            "remote_bindings": {
                "type": "object",
                "properties": {
                    "paratranz": {
                        "type": "object",
                        "required": ["project_id", "project_name", "endpoint"],
                        "properties": {
                            "project_id": {"type": "integer", "minimum": 1},
                            "project_name": {"type": "string"},
                            "endpoint": {"type": "string", "format": "uri", "minLength": 1},
                            "account_user_id": {"type": ["integer", "null"], "minimum": 1},
                            "bound_at": {"type": ["string", "null"], "format": "date-time"},
                            "validated_at": {"type": ["string", "null"], "format": "date-time"},
                        },
                        "additionalProperties": False,
                    }
                },
                "additionalProperties": True,
            },
            "legacy": {"type": "object"},
        },
        "additionalProperties": True,
    },
    EntityKind.VARIANT: {
        "type": "object",
        "required": ["project_id", "translations", "labels", "label_library"],
        "properties": {
            "project_id": {"type": "string", "minLength": 1, "maxLength": 64},
            "translations": {"type": "object", "additionalProperties": {"type": "string"}},
            "labels": {
                "type": "object",
                "additionalProperties": {
                    "type": "array",
                    "items": {"type": "string"},
                    "uniqueItems": True,
                },
            },
            "label_library": {"type": "object"},
            "snapshot_revision": {"type": "integer", "minimum": 0},
            "source_fingerprints": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["namespace", "sha256"],
                    "properties": {
                        "namespace": {"type": "string", "minLength": 1},
                        "sha256": {
                            "type": ["string", "null"],
                            "pattern": "^[0-9a-f]{64}$",
                        },
                    },
                    "additionalProperties": False,
                },
            },
            "entries": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": [
                        "entry_key",
                        "translation",
                        "stage",
                        "labels",
                        "provenance",
                        "revision",
                        "tombstone",
                    ],
                    "properties": {
                        "entry_key": {
                            "type": "object",
                            "required": ["namespace", "local_key"],
                            "properties": {
                                "namespace": {"type": "string", "minLength": 1},
                                "local_key": {"type": "string", "minLength": 1},
                                "original": {"type": "string"},
                            },
                            "additionalProperties": False,
                        },
                        "translation": {"type": "string"},
                        "stage": {"enum": [-1, 0, 1, 2, 3, 5, 9]},
                        "labels": {
                            "type": "array",
                            "items": {"type": "string", "minLength": 1},
                            "uniqueItems": True,
                        },
                        "provenance": {"type": "array", "items": {"type": "object"}},
                        "external_refs": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "required": ["system", "scope", "opaque_id", "metadata"],
                                "properties": {
                                    "system": {"type": "string", "minLength": 1},
                                    "scope": {"type": "string", "minLength": 1},
                                    "opaque_id": {"type": ["string", "integer", "number", "boolean", "null"]},
                                    "metadata": {"type": "object"},
                                },
                                "additionalProperties": False,
                            },
                        },
                        "revision": {"type": "integer", "minimum": 0},
                        "tombstone": {"type": "boolean"},
                        "inferred_fields": {
                            "type": "array",
                            "items": {"type": "string"},
                            "uniqueItems": True,
                        },
                    },
                    "additionalProperties": False,
                },
            },
            "legacy": {"type": "object"},
        },
        "additionalProperties": True,
    },
    EntityKind.SESSION: {
        "type": "object",
        "required": [
            "name",
            "messages",
            "history",
            "project_id",
            "variant_id",
            "owner",
            "created_at",
            "last_active_at",
            "assistant_state",
            "transcript_manifest",
        ],
        "properties": {
            "name": {"type": "string", "minLength": 1},
            "messages": {"type": "array", "items": {"type": "object"}},
            "project_id": {"type": ["string", "null"]},
            "variant_id": {"type": ["string", "null"]},
            "history": {"type": "array", "items": {"type": "object"}},
            "owner": {
                "type": "object",
                "required": ["owner_id", "entrypoint", "session_id"],
                "properties": {
                    key: {"type": "string", "minLength": 1} for key in ("owner_id", "entrypoint", "session_id")
                },
            },
            "created_at": {"type": "string", "minLength": 1},
            "last_active_at": {"type": "string", "minLength": 1},
            "assistant_state": {
                "type": "object",
                "properties": {
                    "requests": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"dispatches": {"type": "array", "items": {"type": "object"}}},
                        },
                    }
                },
            },
            "transcript_manifest": {"type": "object"},
        },
        "additionalProperties": True,
    },
}


def schema_for(kind: EntityKind) -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "required": ["schema_version", "entity_type", "id", "revision", "data"],
        "properties": {
            **_COMMON_PROPERTIES,
            "schema_version": {"const": schema_version_for(kind)},
            "entity_type": {"const": kind.value},
            "data": _DATA_SCHEMAS[kind],
        },
        "additionalProperties": False,
    }


def parse_json_bytes(raw: bytes) -> dict[str, Any]:
    try:
        text = raw.decode("utf-8")
        value = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise SchemaValidationError("INVALID_JSON", "Persistence document is not strict UTF-8 JSON.") from exc
    if not isinstance(value, dict):
        raise SchemaValidationError("INVALID_ROOT", "Persistence document root must be an object.")
    return value


def version_of(document: dict[str, Any]) -> int:
    version = document.get("schema_version", 1)
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise SchemaValidationError("INVALID_SCHEMA_VERSION", "schema_version must be a positive integer.")
    return version


def _object_items(validator, schema, instance, parent_schema):
    # Histories are arrays of opaque JSON objects. For that exact schema,
    # checking types needs no per-message validator allocation. Every richer
    # schema and every invalid value uses the standard validator and diagnostics.
    if schema == {"type": "object"} and isinstance(instance, list) and all(isinstance(item, dict) for item in instance):
        return
    yield from Draft202012Validator.VALIDATORS["items"](validator, schema, instance, parent_schema)


_EXACT_JSON_TYPES = {
    "array": list,
    "boolean": bool,
    "integer": int,
    "null": type(None),
    "object": dict,
    "string": str,
}


def _builtin_json_type(validator, expected, instance, schema):
    # This local validator accepts exact built-in types without the general
    # type-checker dispatch. Keep Draft's checks and errors for unions, numeric
    # coercions (such as integral floats), subclasses and invalid values.
    if type(expected) is str and _EXACT_JSON_TYPES.get(expected) is type(instance):
        return
    yield from Draft202012Validator.VALIDATORS["type"](validator, expected, instance, schema)


_PersistenceValidator = local_schema_validator({"items": _object_items, "type": _builtin_json_type})


def validate_v2(document: dict[str, Any], ref: EntityRef) -> PersistenceDto:
    view = variant_validation_view(document, ref)
    with schema_execution(_PersistenceValidator, schema_for(ref.kind)) as validator:
        errors = sorted(
            ((error, view.original_path(error.absolute_path)) for error in validator.iter_errors(view.document)),
            key=lambda item: item[1],
        )
    if errors:
        error, path = errors[0]
        pointer = _json_pointer(path)
        raise SchemaValidationError("SCHEMA_VALIDATION_FAILED", error.message, pointer=pointer)

    identity = str(document["id"])
    try:
        OpaqueId(identity)
    except ValueError as exc:
        raise SchemaValidationError("INVALID_INTERNAL_ID", str(exc), pointer="/id") from exc
    if identity != ref.identity.value:
        raise SchemaValidationError(
            "REFERENCE_ID_MISMATCH",
            "File identity does not match its requested reference.",
            pointer="/id",
        )

    data = document["data"]
    _validate_semantics(ref, data)
    version = version_of(document)
    envelope = SchemaEnvelope(
        schema_version=version,
        entity_type=ref.kind,
        identity=identity,
        revision=int(document["revision"]),
        data=data,
    )
    if ref.kind is EntityKind.PROJECT:
        return ProjectDto(envelope)
    if ref.kind is EntityKind.VARIANT:
        return VariantDto(envelope)
    return SessionDto(envelope)


def serialize_document(document: dict[str, Any]) -> bytes:
    return json.dumps(
        document,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _validate_semantics(ref: EntityRef, data: dict[str, Any]) -> None:
    if ref.kind is EntityKind.PROJECT:
        if data["sources"] and "source_relations" not in data:
            raise SchemaValidationError(
                "SOURCE_RELATIONS_REQUIRED",
                "Projects with registered sources must declare their source relation graph.",
                pointer="/data/source_relations",
            )
        variant_ids = data["variant_ids"]
        for index, value in enumerate(variant_ids):
            try:
                OpaqueId(value)
            except ValueError as exc:
                raise SchemaValidationError(
                    "INVALID_VARIANT_REFERENCE",
                    str(exc),
                    pointer=f"/data/variant_ids/{index}",
                ) from exc
        active = data["active_variant_id"]
        if active is not None and active not in variant_ids:
            raise SchemaValidationError(
                "BROKEN_ACTIVE_VARIANT_REFERENCE",
                "active_variant_id must refer to a listed variant.",
                pointer="/data/active_variant_id",
            )
        _validate_paratranz_binding(data)
        try:
            SourceRegistrySnapshot.from_project_data(data)
        except (KeyError, TypeError, ValueError) as exc:
            raise SchemaValidationError(
                "INVALID_SOURCE_REGISTRY",
                str(exc),
                pointer="/data/sources",
            ) from exc
        return

    if ref.kind is EntityKind.VARIANT:
        project_id = data["project_id"]
        try:
            OpaqueId(project_id)
        except ValueError as exc:
            raise SchemaValidationError("INVALID_PROJECT_REFERENCE", str(exc), pointer="/data/project_id") from exc
        if project_id != ref.project_id.value:
            raise SchemaValidationError(
                "PROJECT_REFERENCE_MISMATCH",
                "Variant project reference does not match the requested parent.",
                pointer="/data/project_id",
            )
        fingerprints = data.get("source_fingerprints", ())
        namespaces = {item["namespace"] for item in fingerprints}
        if len(namespaces) != len(fingerprints):
            raise SchemaValidationError(
                "DUPLICATE_SOURCE_NAMESPACE",
                "Variant source namespaces must be unique.",
                pointer="/data/source_fingerprints",
            )
        entry_keys: set[tuple[str, str, str | None]] = set()
        for index, entry in enumerate(data.get("entries", ())):
            key = entry["entry_key"]
            identity = (key["namespace"], key["local_key"], key.get("original"))
            if identity in entry_keys:
                raise SchemaValidationError(
                    "DUPLICATE_VARIANT_ENTRY",
                    "Variant entries must have unique EntryKeys.",
                    pointer=f"/data/entries/{index}/entry_key",
                )
            entry_keys.add(identity)
            if key["namespace"] not in namespaces:
                raise SchemaValidationError(
                    "UNDECLARED_SOURCE_NAMESPACE",
                    "Variant entry namespace must have a source fingerprint.",
                    pointer=f"/data/entries/{index}/entry_key/namespace",
                )
        return

    owner = data["owner"]
    if owner["session_id"] != ref.identity.value or any(
        owner.get(key) != data[key] for key in ("project_id", "variant_id")
    ):
        raise SchemaValidationError(
            "SESSION_OWNER_MISMATCH", "Session scope does not match its saved owner.", pointer="/data/owner"
        )
    project_id = data["project_id"]
    variant_id = data["variant_id"]
    for key, value in (("project_id", project_id), ("variant_id", variant_id)):
        if value is not None:
            try:
                OpaqueId(value)
            except ValueError as exc:
                raise SchemaValidationError(
                    f"INVALID_{key.upper()}",
                    str(exc),
                    pointer=f"/data/{key}",
                ) from exc
    if variant_id is not None and project_id is None:
        raise SchemaValidationError(
            "BROKEN_SESSION_REFERENCE",
            "A Session variant reference requires a Project reference.",
            pointer="/data/variant_id",
        )


def _validate_paratranz_binding(data: dict[str, Any]) -> None:
    remote_bindings = data.get("remote_bindings") or {}
    binding = remote_bindings.get("paratranz")
    if binding is None:
        return

    endpoint = binding["endpoint"]
    try:
        parsed = urlsplit(endpoint)
    except ValueError as exc:
        raise SchemaValidationError(
            "INVALID_PARATRANZ_ENDPOINT",
            "ParaTranz endpoint must be an absolute HTTP(S) URL without credentials, query, or fragment.",
            pointer="/data/remote_bindings/paratranz/endpoint",
        ) from exc
    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise SchemaValidationError(
            "INVALID_PARATRANZ_ENDPOINT",
            "ParaTranz endpoint must be an absolute HTTP(S) URL without credentials, query, or fragment.",
            pointer="/data/remote_bindings/paratranz/endpoint",
        )

    for field_name in ("bound_at", "validated_at"):
        value = binding.get(field_name)
        if value is None:
            continue
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise SchemaValidationError(
                "INVALID_PARATRANZ_TIMESTAMP",
                f"ParaTranz {field_name} must be an ISO 8601 timestamp.",
                pointer=f"/data/remote_bindings/paratranz/{field_name}",
            ) from exc


def _reject_duplicate_keys(pairs: Iterable[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_non_finite(value: str) -> None:
    raise ValueError(f"non-finite number: {value}")


def _json_pointer(path: Iterable[object]) -> str:
    parts = [str(part).replace("~", "~0").replace("/", "~1") for part in path]
    return "" if not parts else "/" + "/".join(parts)


__all__ = [
    "parse_json_bytes",
    "schema_for",
    "serialize_document",
    "validate_v2",
    "version_of",
]
