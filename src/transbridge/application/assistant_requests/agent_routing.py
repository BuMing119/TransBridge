# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Route explicit investigation inputs without requiring an unrelated ready item."""

from .agent_messages import queue_message, supplement_target
from .models import RequestError


def continue_command(run_id):
    return f"继续调查 {run_id}"


def investigation_targets(batch, candidates, *, resume_enabled, messaging_enabled):
    targets = {}
    for source in batch.sources:
        supplement = supplement_target(source.text) if messaging_enabled else ""
        for request in candidates:
            if request.terminal or source.scope != request.scope:
                continue
            for dispatch in request.dispatches:
                if not dispatch.delegation or dispatch.execution.request_revision != request.revision:
                    continue
                if (
                    resume_enabled
                    and dispatch.delegation.result_ref
                    and dispatch.status in {"completed", "partial"}
                    and source.text.strip() == continue_command(dispatch.run_id)
                ) or (
                    supplement
                    and supplement == dispatch.run_id
                    and dispatch.status == "running"
                    and not request.pause_reasons
                ):
                    targets[source.message_id] = request.request_id
    return targets


def route_supplements(service, context, state, batch):
    """The routing receipt owns the enqueue when every original item is already busy."""
    runtime = getattr(service, "agent_runtime", None)
    if not getattr(runtime, "messaging_enabled", False) or not runtime.enabled:
        return ()
    receipts = {r["local_id"]: r for r in batch["receipts"] if r["status"] == "applied"}
    directives = batch["proposal"]["directives"]
    results = []
    for source in batch["sources"]:
        text = source["text"]
        target = supplement_target(text)
        if not target:
            continue
        identity = source["message_id"]
        matches = [d for d in directives if d["message_id"] == identity]
        if len(matches) != 1:
            continue
        directive = matches[0]
        receipt = receipts.get(directive["local_id"])
        if not receipt or directive["action"] != "RESUME" or tuple(directive["span"]) != (0, len(text)):
            continue
        arguments = {"run_id": target, "source_message_id": identity}
        try:
            result = queue_message(service, context, receipt["request_id"], state, arguments)
        except RequestError as exc:
            if exc.code not in {
                "REQUEST_SCOPE_MISMATCH",
                "REQUEST_STATE_CHANGED",
                "ARTIFACT_UNAVAILABLE",
                "REQUEST_PROTOCOL_INVALID",
            }:
                raise
            result = {"source_message_id": identity, "status": "undelivered", "reason": exc.code}
        results.append(result)
    return tuple(results)
