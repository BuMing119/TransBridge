# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Validate the Session manifest edges of request archives and delegated results."""

from .models import BackupVerificationError
from .schema_versions import validate_session_version


def validated_request_material(session_id, version, state, manifest, store):
    from transbridge.application.assistant_requests.archival import hydrate_request_state
    from transbridge.application.assistant_requests.transcript import AttachmentRef

    if not state.get("request_archives") and "delegation_format" not in state:
        return state
    hydrated = hydrate_request_state(state, session_id, store)
    committed = {ref.path: ref for ref in manifest.artifacts}
    archives = (AttachmentRef.from_dict(entry["artifact"]) for entry in state.get("request_archives", ()))
    if any(committed.get(ref.path) != ref for ref in archives):
        raise BackupVerificationError("request archive lacks its committed manifest reference")
    validate_session_version(version, hydrated)
    pending = hydrated.get("pending_agent_results", {})
    if not isinstance(pending, dict):
        raise BackupVerificationError("pending investigation results must be keyed by run ID")
    running = set()
    for request in hydrated.get("requests", ()):
        for dispatch in request.get("dispatches", ()):
            if "delegation" in dispatch:
                if dispatch.get("status") == "running":
                    running.add(dispatch.get("run_id"))
                path = dispatch["delegation"].get("result_ref", "")
                if path and path not in committed:
                    raise BackupVerificationError("delegated result lacks its committed manifest reference")
    for run_id, value in pending.items():
        ref = AttachmentRef.from_dict(value)
        if run_id not in running or committed.get(ref.path) != ref:
            raise BackupVerificationError("pending investigation result lacks a running dispatch or manifest reference")
    return hydrated
