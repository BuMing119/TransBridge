# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bind one logical transfer to its workers, including resumable download reviews."""

from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from itertools import batched
from uuid import uuid4

from transbridge.application.local_logs import start_group
from transbridge.application.security.diagnostic_logging import diagnostic_credentials
from transbridge.application.tasks.controls import TaskCancelled

_active: ContextVar["TransferLog | None"] = ContextVar("paratranz_transfer", default=None)
_fields: ContextVar[dict] = ContextVar("paratranz_transfer_fields", default={})
_ENTRY_FIELDS = ("id", "key", "original", "translation", "stage", "context", "fileId")


class TransferLog:
    def __init__(self, operation, project_id, *, operation_id="", name="", **fields):
        self.operation_id = operation_id or uuid4().hex
        self.group = start_group("paratranz", operation, name=name or str(project_id), run_id=self.operation_id)
        self.status = "completed"
        self.incomplete = False
        self.group.event("transfer", project_id=project_id, operation_id=self.operation_id, **fields)

    @contextmanager
    def bind(self, credential="", **fields):
        token = _active.set(self)
        try:
            with diagnostic_credentials(credential), step(**fields):
                try:
                    yield
                except Exception as exc:
                    self.status = "cancelled" if cancelled(exc) else "failed"
                    event("transfer_error", **failure(exc))
                    raise
        finally:
            _active.reset(token)

    def close(self):
        if self.incomplete:
            # Keep collecting later successful writes after an isolated projection failure.
            self.group.mark_incomplete()
        self.group.close(self.status)


def failure(exc):
    return {
        "error_type": type(exc).__name__,
        "category": getattr(getattr(exc, "category", None), "value", None),
        "http_status": getattr(exc, "status", None),
    }


def cancelled(exc):
    return isinstance(exc, TaskCancelled) or failure(exc)["category"] == "cancelled"


@contextmanager
def step(**fields):
    token = _fields.set({**_fields.get(), **fields})
    try:
        yield
    finally:
        _fields.reset(token)


def active():
    return _active.get()


def event(kind, **fields):
    log = active()
    if log is not None and log.group.enabled:
        if kind == "detail_unavailable":
            log.incomplete = True
        log.group.event(kind, **{**_fields.get(), **fields})


def observe(project):
    """Keep projections off the disabled path and their errors out of the business operation."""

    @wraps(project)
    def guarded(*args, **kwargs):
        log = active()
        if log is None or not log.group.enabled:
            return
        try:
            project(*args, **kwargs)
        except Exception as exc:
            event("detail_unavailable", projection=project.__name__, error_type=type(exc).__name__)

    return guarded


def rows(kind, values, **fields):
    for batch, items in enumerate(batched(values, 128), 1):
        event(kind, batch=batch, rows=items, **fields)


def wire_record(record):
    """Select only scalar transfer fields, never server metadata, credentials or message bodies."""
    return {
        key: record[key]
        for key in _ENTRY_FIELDS
        if key in record and (record[key] is None or type(record[key]) in (str, int))
    }


@observe
def file_rows(kind, records, file_id, **fields):
    if not isinstance(records, (list, tuple)):
        event("detail_unavailable", file_id=file_id, projection=kind, **fields)
        return
    rows(kind, _selected_records(records, file_id), file_id=file_id, **fields)


def _selected_records(records, file_id):
    for record in records:
        if not isinstance(record, Mapping):
            yield {"invalid_record": True}
            continue
        remote_file = record.get("fileId", record.get("file"))
        if isinstance(remote_file, Mapping):
            remote_file = remote_file.get("id")
        if remote_file is not None and (type(remote_file) is not int or remote_file != file_id):
            yield {"outside_requested_file": True}
            continue
        yield wire_record(record)
