# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Project schema-designated credentials without guessing from field names."""

from collections.abc import Mapping
import re
from typing import Any

from .data_projection import SecretValue, project_business_data
from .redaction import SecretRedactor


def is_credential(value, schema) -> bool:
    return isinstance(value, SecretValue) or (isinstance(schema, Mapping) and schema.get("writeOnly") is True)


def has_secret_fields(schema) -> bool:
    if isinstance(schema, Mapping):
        return is_credential(None, schema) or any(has_secret_fields(item) for item in schema.values())
    return isinstance(schema, (list, tuple)) and any(has_secret_fields(item) for item in schema)


def hidden_argument_values(raw, projected):
    """Protect echoes of credentials explicitly removed from a full argument projection."""
    if isinstance(raw, str) and raw != projected:
        yield raw
    elif isinstance(raw, Mapping):
        for key, value in raw.items():
            yield from hidden_argument_values(value, projected.get(key) if isinstance(projected, Mapping) else None)
    elif isinstance(raw, (tuple, list)):
        for index, value in enumerate(raw):
            yield from hidden_argument_values(value, projected[index] if isinstance(projected, list) else None)


def schema_property(schema: Any, key: str) -> tuple[bool, Any]:
    """Return whether a property is allowed and the schema governing its value."""
    if not isinstance(schema, Mapping):
        return True, None
    properties = schema.get("properties")
    if isinstance(properties, Mapping) and key in properties:
        return True, properties[key]
    pattern_properties = schema.get("patternProperties")
    if isinstance(pattern_properties, Mapping):
        for pattern, child_schema in pattern_properties.items():
            if re.search(str(pattern), key):
                return True, child_schema
    additional = schema.get("additionalProperties", True)
    if additional is False:
        return False, None
    return True, additional if isinstance(additional, Mapping) else None


def project_arguments(args, schema=None, *, declared_only=False):
    """Retain malformed attempts for diagnostics. Retry prompts accept only declared arguments."""
    if is_credential(args, schema):
        return SecretRedactor.REDACTED
    if isinstance(args, Mapping):
        projected = {}
        for key, value in args.items():
            allowed, child_schema = schema_property(schema, str(key))
            if allowed or not declared_only:
                projected[key] = project_arguments(value, child_schema, declared_only=declared_only)
        return projected
    if isinstance(args, (list, tuple)):
        item_schema = schema.get("items") if isinstance(schema, Mapping) else None
        return [project_arguments(value, item_schema, declared_only=declared_only) for value in args]
    return project_business_data(args)
