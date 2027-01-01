# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Route verified check actions even when every parent item is already busy."""

import logging

from .agent_intent import available_checks
from .agent_messages import queue_message
from .models import RequestError

logger = logging.getLogger(__name__)


def investigation_targets(candidates, controls, *, resume_enabled, messaging_enabled):
    targets = {}
    for request, dispatch, actions in available_checks(candidates, controls):
        if not resume_enabled and "recheck" in actions:
            continue
        if not messaging_enabled and "supplement" in actions:
            actions.remove("supplement")
        targets.setdefault(request.request_id, []).append({
            "goal": dispatch.delegation.goal,
            "run_id": dispatch.run_id,
            "version": dispatch.last_sequence,
            "actions": actions,
        })
    return targets


def route_investigations(service, context, state, batch, controls):
    """Enqueue material in the routing transaction. Release task signals only after commit."""
    receipts = {r["local_id"]: r for r in batch["receipts"] if r["status"] == "applied"}
    deliveries = []
    for directive in batch["proposal"]["directives"]:
        proposed = directive.get("investigation")
        receipt = receipts.get(directive["local_id"])
        if not proposed or not receipt or proposed["action"] == "recheck":
            continue
        request_id = receipt["request_id"]
        identity = directive["message_id"]
        if proposed["action"] != "supplement":
            # The routing receipt only accepts the intent. TaskRuntime's control commit
            # replaces this row with the resulting flags and consumes the pending signal.
            command = receipt["directive_id"]
            row = state.setdefault("agent_controls", {}).setdefault(proposed["run_id"], {})
            row["pending"] = {"command": command, "action": proposed["action"]}
            controls.append((request_id, identity, proposed, command))
            continue
        arguments = {"run_id": proposed["run_id"], "source_message_id": identity}
        try:
            result = queue_message(service, context, request_id, state, arguments)
        except RequestError as exc:
            if exc.code not in {
                "REQUEST_SCOPE_MISMATCH",
                "REQUEST_STATE_CHANGED",
                "ARTIFACT_UNAVAILABLE",
                "REQUEST_PROTOCOL_INVALID",
            }:
                raise
            goal = next(
                d.delegation.goal
                for r in service.requests(state)
                if r.request_id == request_id
                for d in r.dispatches
                if d.run_id == proposed["run_id"]
            )
            result = {"source_message_id": identity, "status": "undelivered", "reason": exc.code, "goal": goal}
        deliveries.append(result)
    return tuple(deliveries)


def mark_unconfirmed_controls(state, commands=None):
    """A missing outcome cannot authorize re-sending a signal to a changed job."""
    for row in state.get("agent_controls", {}).values():
        pending = row.get("pending")
        if pending and (commands is None or pending["command"] in commands):
            row["unconfirmed"] = row.pop("pending")["action"]


def dispatch_controls(service, context, controls):
    from .agent_cancellation import control_investigation

    failed = set()
    for request_id, source, proposed, command in controls:
        try:
            control_investigation(service, context, request_id, source, proposed, command=command)
        except (RequestError, OSError) as exc:
            logger.warning("检查操作未能核实，请核对任务状态 (%s)", getattr(exc, "code", type(exc).__name__))
            failed.add(command)
    if failed:
        service.transact(context, lambda state: mark_unconfirmed_controls(state, failed))
