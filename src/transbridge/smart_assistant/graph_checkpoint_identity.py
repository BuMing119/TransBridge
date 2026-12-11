# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bind a graph checkpoint to its definition, caller, and input."""

from __future__ import annotations

import hashlib
import json
from uuid import uuid4

from transbridge.application.tasks import CheckpointExpectation, CheckpointMismatchError, OwnerRef

from .checkpoint_manager import CheckpointManager


def graph_spec_fingerprint(graph) -> str:
    payload = {
        "graph_id": graph.graph_id,
        "entry_node": graph.entry_node,
        "nodes": [CheckpointManager.serialize_value(vars(node)) for node in graph.nodes],
        "edges": [CheckpointManager.serialize_value(vars(edge)) for edge in graph.edges],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def checkpoint_expectation(graph, context, explicit: CheckpointExpectation | None) -> CheckpointExpectation:
    fingerprint = graph_spec_fingerprint(graph)
    if explicit is not None:
        if explicit.spec_fingerprint != fingerprint:
            raise CheckpointMismatchError(
                "checkpoint_graph_spec_mismatch",
                "explicit checkpoint identity does not match graph definition",
            )
        return explicit

    run_id = _context_value(context, "run_id")
    owner_id = _context_value(context, "owner_id")
    entrypoint = _context_value(context, "entrypoint")
    input_fingerprint = _context_value(context, "input_fingerprint")
    if run_id and owner_id and entrypoint and input_fingerprint:
        owner = OwnerRef(
            owner_id,
            entrypoint,
            project_id=_context_value(context, "project_id"),
            variant_id=_context_value(context, "variant_id"),
            session_id=_context_value(context, "session_id"),
        )
        return CheckpointExpectation(run_id, owner, fingerprint, input_fingerprint)

    # Legacy invocations may never resume another caller's checkpoint.
    isolated = uuid4().hex
    owner = OwnerRef(f"legacy-graph-{isolated}", "graph")
    return CheckpointExpectation(f"legacy-graph-run-{isolated}", owner, fingerprint, fingerprint)


def _context_value(context, name: str) -> str | None:
    value = getattr(context, name, None)
    return value if isinstance(value, str) and value.strip() else None
