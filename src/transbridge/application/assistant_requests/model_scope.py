# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Derive account-authorized input without changing the saved conversation or its ownership."""

from .models import ModelBinding, same_account


def _permitted(record, binding):
    return same_account(ModelBinding.from_dict(record.get("model_binding")), binding)


def scoped_state(state, model_binding):
    """Project the request and context indexes for model preparation, never for persistence."""
    allowed = [r for r in state.get("requests", ()) if _permitted(r, model_binding)]
    request_ids = {r["request_id"] for r in allowed}
    result = {
        **state,
        "requests": allowed,
        "ingress": [i for i in state.get("ingress", ()) if _permitted(i, model_binding)],
        "batches": [b for b in state.get("batches", ()) if _permitted(b["batch"], model_binding)],
    }
    for key in ("context_heads", "context_pending", "context_waits"):
        if key in state:
            result[key] = {identity: value for identity, value in state[key].items() if identity in request_ids}
    for key in ("message_owners", "result_owners"):
        if key in state:
            result[key] = {identity: owner for identity, owner in state[key].items() if owner in request_ids}
    return result


def scoped_history(state, history, model_binding, *, batch=None):
    """Use durable ownership, never a role, a display name or an untrusted message annotation."""
    if model_binding is None and not any(
        entry.get("model_binding") for key in ("requests", "ingress") for entry in state.get(key, ())
    ):
        return list(history)
    scoped = scoped_state(state, model_binding)
    requests = scoped["requests"]
    allowed = set(scoped.get("message_owners", ())) | set(scoped.get("result_owners", ()))
    for request in requests:
        allowed.update(e["reference"] for e in request.get("evidence", ()) if e["kind"] == "answer")
    for entry in scoped["batches"]:
        allowed.update(
            "reply-" + receipt["directive_id"]
            for receipt in entry["batch"].get("receipts", ())
            if receipt["status"] in {"applied", "clarified"} and not receipt["request_id"]
        )
    for item in scoped["ingress"]:
        if batch is None or item["status"] == "applied" or item["batch_id"] == batch.batch_id:
            allowed.add(item["message_id"])
    return [record for record in history if record.get("role") == "system" or record.get("message_id") in allowed]
