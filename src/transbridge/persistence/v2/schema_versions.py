# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Entity-specific schema support and the Session delegation write boundary."""

from typing import Any

from .ids import EntityKind
from .models import SCHEMA_VERSION, ReadOnlyWriteRefused, SchemaValidationError

_DELEGATED_SESSION_VERSION = 6


def supported_versions(kind: EntityKind) -> tuple[int, ...]:
    if kind is EntityKind.SESSION:
        return (SCHEMA_VERSION, _DELEGATED_SESSION_VERSION)
    return (SCHEMA_VERSION,)


def session_write_version(state: dict[str, Any]) -> int:
    # Admission publishes this marker with the dispatches. It survives compaction
    # even when every delegated request has moved into an immutable archive.
    if "delegation_format" in state:
        marker = state["delegation_format"]
        if type(marker) is not int or marker != 1:
            raise SchemaValidationError(
                "SESSION_DELEGATION_FORMAT_INVALID",
                "Unsupported Session delegation format.",
                pointer="/data/assistant_state/delegation_format",
            )
        return _DELEGATED_SESSION_VERSION
    return SCHEMA_VERSION


def validate_session_version(version: int, state: dict[str, Any]) -> None:
    if version != session_write_version(state):
        raise SchemaValidationError(
            "SESSION_SCHEMA_MISMATCH",
            "Session schema version does not match the committed delegation format.",
            pointer="/schema_version",
        )
    if version != SCHEMA_VERSION:
        return
    for key in ("pending_agent_results", "agent_messages", "agent_choices"):
        if key in state:
            raise SchemaValidationError(
                "SESSION_DELEGATION_UNPROTECTED",
                "Investigation data cannot be saved in an ordinary Session.",
                pointer=f"/data/assistant_state/{key}",
            )
    # Older readers reject even a null delegation key on ordinary dispatches.
    requests = state.get("requests", [])
    if not isinstance(requests, (list, tuple)):
        raise SchemaValidationError("SESSION_REQUESTS_INVALID", "Session requests must be an array.")
    for request in requests:
        if not isinstance(request, dict):
            continue
        dispatches = request.get("dispatches", [])
        if not isinstance(dispatches, (list, tuple)):
            raise SchemaValidationError("SESSION_DISPATCHES_INVALID", "Request dispatches must be an array.")
        if any(isinstance(dispatch, dict) and "delegation" in dispatch for dispatch in dispatches):
            raise SchemaValidationError(
                "SESSION_DELEGATION_UNPROTECTED",
                "A delegated dispatch cannot be saved in an ordinary Session.",
                pointer="/data/assistant_state/requests",
            )


def refuse_schema_downgrade(existing: int, proposed: int) -> None:
    if proposed < existing:
        raise ReadOnlyWriteRefused(
            "SCHEMA_DOWNGRADE_REFUSED", "Refusing to overwrite a protected record with an older schema."
        )
