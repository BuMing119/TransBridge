# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Route desktop model work and committed receipts to request-owned local details."""

from contextlib import nullcontext
from dataclasses import dataclass, field
from threading import RLock

from transbridge.application.local_logs import LogGroup, bind_group, start_group

from .models import RequestStatus

_VISIBLE = (
    "role",
    "content",
    "name",
    "tool_call_id",
    "is_error",
    "display_summary",
    "display_duplicate_of",
)


@dataclass(frozen=True)
class TurnTrace:
    """Capture immutable ownership before crossing a worker or queued callback boundary."""

    group: LogGroup | None = None
    metadata: dict = field(default_factory=dict)

    def bind(self, **fields):
        return bind_group(self.group, **self.metadata, **fields) if self.group is not None else nullcontext()

    def event(self, kind, **fields):
        if self.group is not None:
            self.group.event(kind, **self.metadata, **fields)

    def conversation(self, records, *, phase="before_preparation"):
        if self.group is None:
            return
        # Provider blocks can contain hidden reasoning. The provider adapter records actual
        # tool arguments, while this projection records what the conversation exposed.
        messages, ids = [], []
        for record in records:
            if record.get("role") in {"user", "assistant", "tool"}:
                # The protocol omits local IDs. Keep them alongside each position so
                # an unmodified message can reuse the same material as the SDK input.
                messages.append({key: record[key] for key in _VISIBLE if key in record})
                ids.append(record.get("message_id"))
        if messages:
            self.event("conversation", phase=phase, messages=messages, message_ids=ids)


class RequestLogs:
    """Owned by one RequestService. Foreground leases can change without ending the request."""

    def __init__(self):
        self._lock = RLock()
        self._groups = {}
        self._closed = False

    def _capture(self, context, identity, **metadata):
        if not context.session_id or not identity:
            return TurnTrace()
        key = (context.owner_id, context.session_id, identity)
        with self._lock:
            if self._closed:
                return TurnTrace()
            group = self._groups.get(key)
            if group is None:
                group = start_group(
                    "assistant", "助手", owner=context.owner_id, session_id=context.session_id, run_id=identity
                )
                if not group.enabled:
                    return TurnTrace()
                self._groups[key] = group
            return TurnTrace(group, {"project_id": context.project_id, "variant_id": context.variant_id, **metadata})

    def turn(self, context, admission, batch=None):
        if context is None or admission is None or context.session_id != admission.session_id:
            return TurnTrace()
        batch_id = batch.batch_id if admission.stage == "routing" and batch else ""
        model = admission.model_binding
        return self._capture(
            context,
            admission.request_id or batch_id,
            actor="main",
            stage=admission.stage,
            request_id=admission.request_id,
            batch_id=batch_id,
            turn_id=admission.turn_id,
            request_revision=admission.request_revision,
            preset_name=model.name if model else "",
            preset_revision=model.revision if model else None,
        )

    def delegation(self, context, run):
        return self._capture(
            context,
            run.request_id,
            actor="agent",
            request_id=run.request_id,
            request_revision=run.revision,
            dispatch_id=run.dispatch_id,
            agent_run_id=run.run_id,
            preset_name=run.model_display_name,
            preset_revision=run.config_revision,
        )

    def committed(self, context, state, additions, cause=None):
        """Only committed commands can link a routing batch or close a request."""
        with self._lock:
            if not self._groups:
                return
            scope = (context.owner_id, context.session_id)
            try:
                self._routing(scope, state, additions)
                self._receipts(scope, state, additions, cause)
                for request in state.get("requests", ()):
                    key = (*scope, request["request_id"])
                    if key not in self._groups or request["status"] in (RequestStatus.OPEN, RequestStatus.STOPPING):
                        continue
                    group = self._groups.pop(key)
                    group.event("request_finished", request_id=key[-1], status=request["status"])
                    group.close(request["status"])
            except (TypeError, KeyError, ValueError, AttributeError):
                # The business command is durable. Unexpected legacy data must never
                # make a caller retry a committed operation or expose its contents.
                for key, group in self._groups.items():
                    if key[:2] == scope:
                        group.mark_incomplete()

    def _routing(self, scope, state, additions):
        for item in state.get("batches", ()):
            batch = item["batch"]
            key = (*scope, batch["batch_id"])
            if item["status"] == "routing" or key not in self._groups:
                continue
            group = self._groups[key]
            targets = sorted({
                receipt["request_id"]
                for receipt in batch.get("receipts", ())
                if receipt["status"] == "applied" and receipt.get("request_id")
            })
            log = TurnTrace(group, {"actor": "main", "batch_id": key[-1]})
            log.event("routing_result", status=item["status"], request_ids=targets)
            if item["status"] == "applied":
                log.conversation(additions, phase="committed")
            # Direct replies finish here. A split batch has no single request owner.
            # Subsequent execution groups contain their own complete model inputs.
            del self._groups[key]
            if len(targets) == 1 and (*scope, targets[0]) not in self._groups:
                self._groups[(*scope, targets[0])] = group
            else:
                group.close("completed" if item["status"] == "applied" else item["status"])

    def _receipts(self, scope, state, additions, cause):
        for record in additions:
            owner = state.get("message_owners", {}).get(record.get("message_id"))
            group = self._groups.get((*scope, owner))
            if group is not None:
                trace = TurnTrace(group, {"actor": "main", "request_id": owner})
                trace.conversation([record], phase="committed")
        if cause is None or cause.operation not in {
            "confirmation.presented",
            "confirmation.approved",
            "confirmation.ignored",
        }:
            return
        for owner in cause.references.get("request_ids", ()):
            group = self._groups.get((*scope, owner))
            if group is None:
                continue
            saved = state.get("confirmations", {}).get(owner, {})
            steps = saved.get("parsed", {}).get("steps", ())
            group.event(
                "confirmation",
                request_id=owner,
                turn_id=cause.references.get("turn_id"),
                decision=cause.operation,
                calls=[{"tool": step["tool"], "tool_call_id": step.get("tool_call_id")} for step in steps],
                executed=False if cause.operation == "confirmation.ignored" else None,
            )

    def close(self):
        with self._lock:
            self._closed = True
            for group in self._groups.values():
                group.close("interrupted")
            self._groups.clear()
