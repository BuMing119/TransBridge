# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bind a single accepted card to the exact guarded invocations it displayed."""

from copy import deepcopy

from transbridge.application.assistant_requests.operation_confirmation import (
    OperationConfirmation,
    operation_confirmation,
)
from transbridge.application.security.hitl import ConfirmationAuthority
from transbridge.application.tools.contracts import ToolInvocation

from .tool_registry import ToolRegistry


class CardApproval:
    """Keep live capabilities out of model arguments, saved cards and graph checkpoints."""

    def __init__(self, steps, mode, context):
        self._plan = mode == "plan"
        self._authority = ConfirmationAuthority(ttl_seconds=60.0)
        self._operations = {}
        self._tokens = {}
        self._scope = context.request_context
        self._gate = None
        for index, step in enumerate(steps):
            name, args = step["tool"], step.get("args", {})
            spec = ToolRegistry.get(name)
            policy = operation_confirmation(name, args, spec)
            if policy is OperationConfirmation.DIRECT or (self._plan and policy is OperationConfirmation.ADMIN):
                continue
            invocation = ToolInvocation(name, args, context.owner_id, context.plan_hash)
            self._operations[index] = (invocation, _capture_target(name, args, context))

    def approve(self, steps, context):
        self._gate = context.assistant_gate
        for index, (invocation, target) in self._operations.items():
            step = steps[index]
            key = f"step_{step['id']}" if self._plan else id(step)
            token = self._authority.issue(owner_id=invocation.owner_id, request_hash=invocation.request_hash)
            self._tokens[key] = (step, token, target)

    def applies(self, context):
        return bool(self._tokens) and context.assistant_gate is self._gate and context.request_context == self._scope

    def bind(self, context, step, *, node_id=None):
        key = node_id if self._plan else id(step)
        entry = self._tokens.get(key)
        if entry is None or (not self._plan and step is not entry[0]):
            return False
        _, token, target = entry
        context.confirmation_authority = self._authority
        context.confirmation_token = token
        for name, value in target.items():
            object.__setattr__(context, name, value)
        return True


def _capture_target(name, args, context):
    spec = ToolRegistry.get(name)
    if getattr(spec, "input_paths", ()) or getattr(spec, "output_paths", ()):
        return {"confirmed_task_paths": (name, deepcopy(args))}
    if name == "upload_entries":
        from .tools._project_upload import capture_upload_target

        capture_upload_target(args, context)
        return {"confirmed_upload_target": context.confirmed_upload_target}
    if name == "manage_entry_labels":
        from .tools._editor_labels import capture_label_scope

        capture_label_scope(args, context)
        return {key: vars(context)[key] for key in ("collection", "filter_state") if key in vars(context)}
    return {}
