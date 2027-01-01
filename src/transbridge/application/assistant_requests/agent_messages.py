# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Deliver accepted user material to one live investigation at a model-turn boundary."""

from transbridge.application.contracts import JobRef
from transbridge.application.tasks import JobState, OwnerRef, TaskAccessError
from transbridge.application.tools.schema import validate_arguments

from .agent_access import require_agent_access
from .agent_usage import require_active_run
from .attachments import attachment_snapshot
from .models import RequestError, UserRequest
from .task_controls import agent_dispatch

SEND_MESSAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "run_id": {"type": "string", "minLength": 1},
        "source_message_id": {"type": "string", "minLength": 1},
    },
    "required": ["run_id", "source_message_id"],
    "additionalProperties": False,
}


def _request_spans(batch, request, message_id, text, action, dispatch):
    # A single input can create several requests, even in the same project.
    # Only the committed spans for this request are available to its child.
    applied = {
        receipt["local_id"]
        for receipt in batch.get("receipts", ())
        if receipt["status"] == "applied" and receipt["request_id"] == request.request_id
    }
    if not any(
        row["message_id"] == message_id and row["text"] == text and row.get("kind") == "user"
        for row in batch.get("sources", ())
    ):
        return ()
    own, other, matched = [], [], []
    for directive in (batch.get("proposal") or {}).get("directives", ()):
        if directive["message_id"] != message_id:
            continue
        start, end = directive["span"]
        if not 0 <= start < end <= len(text):
            return ()
        proposed = directive.get("investigation", {})
        follow_up = directive["action"] == "FOLLOW_UP"
        if (
            directive["local_id"] in applied
            and proposed.get("action") == action
            and (
                action is None
                or (
                    directive.get("target_id") == (request.related_to if follow_up else request.request_id)
                    and (request.revision == 1 if follow_up else directive["expected_revision"] == request.revision)
                )
            )
            and (
                dispatch is None
                or (proposed["run_id"] == dispatch.run_id and proposed["version"] == dispatch.last_sequence)
            )
        ):
            own.append((start, end))
            matched.append((directive, text[start:end]))
        else:
            other.append((start, end))
    if any(start < right and left < end for start, end in own for left, right in other):
        return ()
    return tuple(matched)


def action_sources(request, state, action=None, dispatch=None):
    ids = request.source_message_ids
    if request.revisions:
        boundary = request.revisions[-1].source_message_id
        if boundary not in ids:
            return {}
        ids = ids[ids.index(boundary) :]
    allowed = set(ids)
    batches = {
        b["batch"]["batch_id"]: b["batch"]
        for b in state.get("batches", ())
        if b["status"] in {"applied", "needs_clarification"}
    }
    result = {}
    scope = dict(request.scope)
    for row in state.get("ingress", ()):
        identity = row["message_id"]
        if (
            identity not in allowed
            or row["status"] != "applied"
            or row.get("management_kind")
            or not row["text"].strip()
        ):
            continue
        if any(scope.get(k) != row["context"].get(k) for k in ("owner_id", "session_id", "project_id", "variant_id")):
            continue
        if state.get("message_owners", {}).get(identity, request.request_id) != request.request_id:
            continue
        text = row["text"]
        excerpts = _request_spans(batches.get(row.get("batch_id"), {}), request, identity, text, action, dispatch)
        if excerpts:
            result[identity] = text, excerpts
    return result


def _management_origin(request, state):
    """Follow trusted restart and replan receipts for local model choice only."""
    seen = set()
    while request.revision == 1 and request.source_message_ids and request.request_id not in seen:
        seen.add(request.request_id)
        source = request.source_message_ids[0]
        command = state.get("management_commands", {}).get(source)
        if not command:
            break
        row = next((i for i in state.get("ingress", ()) if i["message_id"] == source), None)
        if (
            not row
            or row.get("status") != "applied"
            or row.get("management_kind") != command["kind"]
            or any(row["context"].get(k) != v for k, v in request.scope)
        ):
            break
        if command["kind"] == "replan":
            original = next((i for i in state["ingress"] if i["message_id"] == row.get("original_message_id")), None)
            if (
                original
                and original["status"] == "applied"
                and not original.get("management_kind")
                and original["context"] == row["context"]
                and original.get("model_binding") == row.get("model_binding")
            ):
                return (original["text"],)
            break
        if (
            command["kind"] != "restart"
            or command["request_ids"] != [request.request_id]
            or not any(e.kind == "retry_of" and e.reference == request.related_to for e in request.evidence)
        ):
            break
        parent = next((r for r in state["requests"] if r["request_id"] == request.related_to), None)
        if not parent:
            break
        previous = UserRequest.from_dict(parent)
        if (
            not previous.terminal
            or previous.session_id != request.session_id
            or previous.scope != request.scope
            or previous.model_binding != request.model_binding
            or previous.goal != request.goal
        ):
            break
        request = previous
        if sources := action_sources(request, state):
            return tuple(text for text, _ in sources.values())
    return ()


def request_instructions(request, state, *, recheck_source="") -> tuple[str, ...]:
    """Local validation only. A model-proposed span may omit the user's model choice."""
    sources = action_sources(request, state, "recheck" if recheck_source else None)
    if not sources and not recheck_source:
        return _management_origin(request, state)
    return tuple(text for key, (text, _) in sources.items() if not recheck_source or key == recheck_source)


def message_sources(request, state) -> list[str]:
    """Publish identifiers only, using the same scope as actual delivery."""
    return list(action_sources(request, state, "supplement"))


def read_source(service, context, sources, identity):
    if identity not in sources:
        raise RequestError("REQUEST_SCOPE_MISMATCH", "未能核对这项检查对应的用户要求")
    expected, excerpts = sources[identity]
    try:
        original = service.input_content(context, identity)
    except RequestError as exc:
        if exc.code != "INPUT_NOT_FOUND":
            raise
        raise RequestError("ARTIFACT_UNAVAILABLE", "用户要求原文缺失") from exc
    attachment = attachment_snapshot(original)
    if (attachment["user_request"] if attachment else original) != expected:
        raise RequestError("ARTIFACT_UNAVAILABLE", "要求与已接纳的原文不符")
    return {"source_message_id": identity, "excerpts": [text for _, text in excerpts]}


def _box(state, dispatch, *, create=False):
    binding = {
        "request_id": dispatch.execution.request_id,
        "revision": dispatch.execution.request_revision,
        "dispatch_id": dispatch.dispatch_id,
        "run_id": dispatch.run_id,
        "job_id": dispatch.job_id,
        "lease_epoch": dispatch.delegation.lease_epoch,
        "scope_ref": dispatch.delegation.scope_ref,
    }
    box = state.get("agent_messages", {}).get(dispatch.run_id)
    if box is None:
        box = {"binding": binding, "sources": [], "deliveries": {}}
        if create:
            state.setdefault("agent_messages", {})[dispatch.run_id] = box
    if box["binding"] != binding:
        raise RequestError("REQUEST_SCOPE_MISMATCH", "补充材料的分派或运行归属不符")
    return box


def close_agent_messages(state, dispatch, reason):
    """Record unacknowledged sources in the same commit as the terminal event."""
    if dispatch.run_id not in state.get("agent_messages", {}):
        return
    box = _box(state, dispatch)
    box["closed"] = True
    for source in box["sources"]:
        if source not in box["deliveries"]:
            box.setdefault("undelivered", {}).setdefault(source, reason)


def queue_message(service, context, request_id, state, arguments):
    """Mutate only the control receipt's transaction. No model-supplied free text."""
    runtime = getattr(service, "agent_runtime", None)
    if not getattr(runtime, "messaging_enabled", False) or not runtime.enabled:
        raise RequestError("REQUEST_PROTOCOL_INVALID", "未启用调查材料补充")
    if validate_arguments(SEND_MESSAGE_SCHEMA, arguments):
        raise RequestError("REQUEST_PROTOCOL_INVALID", "只能引用已接纳的用户输入，修改调查目标或范围请修订请求")
    target, source = arguments["run_id"], arguments["source_message_id"]
    dispatch = require_agent_access(service, context, request_id, target, state=state)
    if dispatch.status != "running" or state.get("agent_controls", {}).get(target, {}).get("cancelled"):
        raise RequestError("REQUEST_STATE_CHANGED", "当前调查已停止接收补充材料")
    actor = OwnerRef(context.owner_id, "smart-assistant", context.project_id, context.variant_id, context.session_id)
    try:
        snapshot = runtime.tasks.get(JobRef(dispatch.job_id, context.owner_id, target), actor)
    except TaskAccessError as exc:
        raise RequestError("REQUEST_STATE_CHANGED", "无法核验补充材料的目标任务") from exc
    request, owned = agent_dispatch(service, state, snapshot)
    if dispatch != owned or snapshot.is_terminal or snapshot.state == JobState.CANCELLING:
        raise RequestError("REQUEST_STATE_CHANGED", "调查已结束或正在取消")
    read_source(service, context, action_sources(request, state, "supplement", dispatch), source)
    box = _box(state, dispatch, create=True)
    if box.get("closed"):
        raise RequestError("REQUEST_STATE_CHANGED", "调查正在生成最终结果")
    if source not in box["sources"]:
        box["sources"].append(source)
    return {
        "run_id": target,
        "source_message_id": source,
        "sequence": box["sources"].index(source) + 1,
        "status": "delivered" if source in box["deliveries"] else "queued",
    }


class AgentInbox:
    """One reader per run. Delivery is acknowledged only after a successful wire attempt."""

    def __init__(self, service, context, run):
        self._service = service
        self._context = context
        self._run = run

    def pending(self):
        state = self._service.state(self._context)
        if self._run.run_id not in state.get("agent_messages", {}):
            return []
        dispatch = require_active_run(self._service, self._context, state, self._run)
        box = _box(state, dispatch)
        pending = [source for source in box["sources"] if source not in box["deliveries"]]
        if not pending or box.get("closed"):
            return []
        require_agent_access(self._service, self._context, self._run.request_id, self._run.run_id, state=state)
        request = next(r for r in self._service.requests(state) if r.request_id == self._run.request_id)
        sources = action_sources(request, state, "supplement", dispatch)
        return [read_source(self._service, self._context, sources, source) for source in pending]

    def confirm_delivery(self, attempt_id, messages):
        if not messages:
            return

        def apply(state):
            dispatch = require_active_run(self._service, self._context, state, self._run)
            box = _box(state, dispatch)
            attempt = state.get("agent_usage", {}).get(attempt_id, {})
            if (
                attempt.get("status") != "settled"
                or attempt.get("outcome") != "completed"
                or any(attempt.get(k) != v for k, v in box["binding"].items())
            ):
                raise RequestError("REQUEST_SCOPE_MISMATCH", "补充材料缺少本次调查的成功调用")
            for message in messages:
                source = message["source_message_id"]
                if (
                    source not in box["sources"]
                    or source in box.get("undelivered", {})
                    or box["deliveries"].setdefault(source, attempt_id) != attempt_id
                ):
                    raise RequestError("REQUEST_STATE_CHANGED", "不能确认其他投递的补充材料")

        self._service.transact(self._context, apply)

    def close_if_empty(self):
        """Serialize finalization against an arrival while the provider was replying."""

        def apply(state):
            dispatch = require_active_run(self._service, self._context, state, self._run)
            box = _box(state, dispatch, create=True)
            if all(source in box["deliveries"] for source in box["sources"]):
                box["closed"] = True

        committed = self._service.transact(self._context, apply)
        return committed["agent_messages"][self._run.run_id].get("closed", False)
