# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Deliver accepted user material to one live investigation at a model-turn boundary."""

from transbridge.application.contracts import JobRef
from transbridge.application.tasks import JobState, OwnerRef, TaskAccessError
from transbridge.application.tools.schema import validate_arguments

from .agent_access import require_agent_access
from .agent_usage import require_active_run
from .attachments import attachment_snapshot
from .models import RequestError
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


_SUPPLEMENT_PREFIX = "补充调查 "


def supplement_command(run_id):
    return _SUPPLEMENT_PREFIX + run_id


def supplement_target(text):
    command, separator, body = text.partition("\n")
    if separator and body.strip() and command.startswith(_SUPPLEMENT_PREFIX):
        return command[len(_SUPPLEMENT_PREFIX) :].strip()
    return ""


def _request_spans(batch, request_id, message_id, text):
    # A single input can create several requests, even in the same project.
    # Only the committed spans for this request are available to its child.
    applied = {
        receipt["local_id"]
        for receipt in batch.get("receipts", ())
        if receipt["status"] == "applied" and receipt["request_id"] == request_id
    }
    own, other = [], []
    for directive in (batch.get("proposal") or {}).get("directives", ()):
        if directive["message_id"] != message_id:
            continue
        start, end = directive["span"]
        if not 0 <= start < end <= len(text):
            return ()
        spans = own if directive["local_id"] in applied else other
        spans.append((start, end))
    if any(start < right and left < end for start, end in own for left, right in other):
        return ()
    return tuple(text[start:end] for start, end in own)


def _sources(request, state):
    ids = request.source_message_ids
    if request.revisions:
        boundary = request.revisions[-1].source_message_id
        if boundary not in ids:
            return {}
        ids = ids[ids.index(boundary) :]
    allowed = set(ids)
    batches = {b["batch"]["batch_id"]: b["batch"] for b in state.get("batches", ()) if b["status"] == "applied"}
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
        if row.get("batch_id"):
            excerpts = _request_spans(batches.get(row["batch_id"], {}), request.request_id, identity, text)
        else:
            excerpts = (text,)
        if excerpts:
            result[identity] = text, excerpts
    return result


def message_sources(request, state) -> list[str]:
    """Publish identifiers only, using the same scope as actual delivery."""
    return list(_sources(request, state))


def _read_material(service, context, sources, identity, run_id):
    if identity not in sources:
        raise RequestError("REQUEST_SCOPE_MISMATCH", "补充材料不属于本次请求修订")
    expected, excerpts = sources[identity]
    try:
        original = service.input_content(context, identity)
    except RequestError as exc:
        if exc.code != "INPUT_NOT_FOUND":
            raise
        raise RequestError("ARTIFACT_UNAVAILABLE", "补充材料原文缺失") from exc
    attachment = attachment_snapshot(original)
    if (attachment["user_request"] if attachment else original) != expected:
        raise RequestError("ARTIFACT_UNAVAILABLE", "补充材料与已接纳的原文不符")
    if target := supplement_target(expected):
        if target != run_id or excerpts != (expected,):
            raise RequestError("REQUEST_SCOPE_MISMATCH", "补充材料只能发送给用户指定的调查")
        excerpts = (expected.partition("\n")[2],)
    return {"source_message_id": identity, "excerpts": list(excerpts)}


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
    _read_material(service, context, _sources(request, state), source, target)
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
        sources = _sources(request, state)
        return [_read_material(self._service, self._context, sources, source, self._run.run_id) for source in pending]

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
