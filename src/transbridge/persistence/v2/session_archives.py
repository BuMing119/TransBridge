# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Validate the Session manifest edges of request archives and delegated results."""

from .models import BackupVerificationError


def validated_request_material(session_id, state, manifest, store=None):
    """Validate visible links first. Only authorized readers provide an archive store."""
    from transbridge.application.assistant_requests.archival import archive_references, hydrate_request_state
    from transbridge.application.assistant_requests.transcript import AttachmentRef

    committed = {ref.path: ref for ref in manifest.artifacts}
    archives = archive_references(state, session_id)
    if any(committed.get(ref.path) != ref for ref in archives):
        raise BackupVerificationError("request archive lacks its committed manifest reference")
    hydrated = (
        hydrate_request_state(state, session_id, store)
        if store is not None and state.get("request_archives")
        else state
    )
    pending = hydrated.get("pending_agent_results", {})
    if not isinstance(pending, dict):
        raise BackupVerificationError("pending investigation results must be keyed by run ID")
    running = set()
    for request in hydrated.get("requests", ()):
        for dispatch in request.get("dispatches", ()):
            if dispatch.get("delegation") is not None:
                if not isinstance(dispatch["delegation"], dict):
                    raise BackupVerificationError("invalid delegated result reference")
                if dispatch.get("status") == "running":
                    running.add(dispatch.get("run_id"))
                path = dispatch["delegation"].get("result_ref", "")
                if not isinstance(path, str) or (path and path not in committed):
                    raise BackupVerificationError("delegated result lacks its committed manifest reference")
    for run_id, value in pending.items():
        ref = AttachmentRef.from_dict(value)
        if run_id not in running or committed.get(ref.path) != ref:
            raise BackupVerificationError("pending investigation result lacks a running dispatch or manifest reference")
    return hydrated
