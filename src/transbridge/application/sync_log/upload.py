# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Record the file planner's decisions and the actual write boundaries, including split imports."""

from contextlib import contextmanager
from uuid import uuid4

from transbridge.application.categorized_upload.diagnostics import transfer_identity

from .scope import TransferLog, active, event, failure, file_rows, observe, rows, step, wire_record


@contextmanager
def upload_log(project_id, files, mode, *, operation="upload"):
    log = TransferLog(operation, project_id, mode=mode, name=files[0].path if files else "", **transfer_identity())
    try:
        with log.bind():
            _selection(files)
            yield
    finally:
        log.close()


@observe
def _selection(files):
    rows(
        "selection",
        (
            {
                "source_id": file.source_id,
                "category_id": file.category_id,
                "path": file.path,
                "count": len(file.entries),
            }
            for file in files
        ),
    )


@observe
def wire_mapping(file, records):
    rows(
        "wire_mapping",
        (
            {"entry_key": entry.identity.to_dict(), "wire_key": record["key"]}
            for entry, record in zip(file.entries, records, strict=True)
        ),
        source_id=file.source_id,
        path=file.path,
    )


@contextmanager
def file_comparison(path, file_id, records, *, remote_path=None, attempt=1):
    with step(path=path, file_id=file_id, remote_path=remote_path or path, comparison=attempt):
        file_rows("upload_local", records, file_id)
        yield


@contextmanager
def decisions(records, source):
    """Stream choices without adding log fields to the immutable upload plan."""
    log = active()
    if log is None or not log.group.enabled:
        yield None
        return
    pending = []

    def selected(index, remote, reason, *, source_changed=False, rename=False):
        pending.append({
            "key": records[index]["key"],
            "remote_key": remote["key"] if remote is not None else None,
            "remote_id": remote.get("id") if remote is not None else None,
            "reason": reason,
            "source_changed": source_changed,
            "rename": rename,
        })
        if len(pending) >= 128:
            event("upload_decisions", source=source, rows=pending)
            pending.clear()

    try:
        yield selected
    finally:
        if pending:
            event("upload_decisions", source=source, rows=pending)


@contextmanager
def write_attempt(phase, records, **fields):
    with step(phase=phase, write_id=uuid4().hex, **fields):
        _submission(records, phase)
        try:
            yield
        except Exception as exc:
            event("write_error", **failure(exc), confirmed_ids=sorted(getattr(exc, "confirmed_ids", ())))
            raise


@observe
def _submission(records, phase):
    # A translation import sends only these three fields, even when a new file
    # supplied the entire source record to the transport.
    if phase == "translation":
        rows("submission", ({key: row[key] for key in ("key", "translation", "stage")} for row in records))
    else:
        rows("submission", _safe_submission(records))


def _safe_submission(records):
    omitted = 0
    for record in records:
        safe = wire_record(record)
        omitted += len(record) - len(safe)
        yield safe
    if omitted:
        event("detail_unavailable", projection="unclassified_upload_fields", omitted=omitted)


@observe
def finish_upload(receipt):
    states = {item.status for item in receipt.files}
    if "uncertain" in states:
        active().status = "uncertain"
    elif states == {"skipped"}:
        active().status = "skipped"
    elif states - {"succeeded", "unchanged"}:
        partial = receipt.succeeded or any(item.source_applied or item.translation_applied for item in receipt.files)
        active().status = "partial" if partial else "cancelled" if "cancelled" in states else "failed"
    rows(
        "upload_results",
        (
            {
                "path": item.path,
                "status": item.status,
                "source_applied": item.source_applied,
                "translation_applied": item.translation_applied,
                "http_status": item.http_status,
            }
            for item in receipt.files
        ),
    )
