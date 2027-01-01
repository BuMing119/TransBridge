# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Build or resume only the first authorized routing group in a Session transaction."""

from uuid import uuid4

from .models import ModelBinding, RequestError
from .routing import RoutingBatch, RoutingSource


def _compatible(first, other):
    return all(
        first.get(key) == other.get(key)
        for key in ("model_binding", "context", "selection", "skill_context", "skill_contexts")
    )


def _pending_group(ingress):
    group = []
    for item in ingress:
        if item["status"] != "pending":
            if group:
                break
            continue
        if group and not _compatible(group[0], item):
            break
        group.append(item)
    return group


def _authorized_sources(inputs, context):
    origin = inputs[0]["context"]
    scope_keys = ("owner_id", "session_id", "project_id", "variant_id")
    if (
        any(origin.get(key) != getattr(context, key) for key in scope_keys)
        or not set(origin["permissions"]).issubset(context.permissions)
        or not set(origin["authorized_roots"]).issubset(context.authorized_roots)
    ):
        raise RequestError("REQUEST_SCOPE_MISMATCH", "此输入的工程或权限已变化，请先核对。")
    scope = tuple(sorted((key, str(origin[key])) for key in scope_keys if origin.get(key) is not None))
    return tuple(RoutingSource(item["message_id"], item["text"], scope) for item in inputs)


def take_batch(state, context):
    if state.get("session_tombstone"):
        return None
    batches = state.setdefault("batches", [])
    ingress = state.get("ingress", ())
    existing = next((b for b in batches if b.get("status") == "routing"), None)
    if existing:
        batch = RoutingBatch.from_dict(existing["batch"])
        inputs = [i for i in ingress if i["status"] == "routing" and i["batch_id"] == batch.batch_id]
        if (
            batch.session_id != context.session_id
            or not inputs
            or any(not _compatible(inputs[0], item) for item in inputs[1:])
            or batch.model_binding != ModelBinding.from_dict(inputs[0].get("model_binding"))
            or batch.sources != _authorized_sources(inputs, context)
        ):
            raise RequestError("REQUEST_SCOPE_MISMATCH", "待处理输入与保存的模型或范围不一致，已停止发送。")
        return batch
    inputs = _pending_group(ingress)
    if not inputs:
        return None
    sources = _authorized_sources(inputs, context)
    binding = ModelBinding.from_dict(inputs[0].get("model_binding"))
    batch = RoutingBatch(uuid4().hex, context.session_id, sources, model_binding=binding)
    batches.append({"batch": batch.to_dict(), "status": "routing"})
    for item in inputs:
        item.update(status="routing", batch_id=batch.batch_id)
    return batch
