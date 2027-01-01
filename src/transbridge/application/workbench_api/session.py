# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Explicit command routing on the transport worker, with one active script per launch."""

from collections.abc import Callable
import logging
from time import monotonic

from transbridge import __version__
from transbridge.sdk.protocol import (
    ENTRY_FIELDS,
    MAX_FRAME,
    MAX_PAGE_SIZE,
    METHODS,
    PIPE_IDLE_SECONDS,
    VERSION,
    WorkbenchError,
    decode_request,
    encode_response,
)

from .live_context import LiveContext
from .ports import ReviewPort, WorkbenchPort
from .queries import Queries
from .scopes import GRANT_SECONDS, MAX_CAPTURED_KEYS, MAX_SCOPES, Grant, deny
from .view_operations import ViewOperations

_LOG = logging.getLogger(__name__)
_MAX_OPERATIONS = 2048
_MAX_REQUEST_BYTES = 16 * 1024 * 1024
_MAX_DELIVERED = 128 * 1024 * 1024


def _permitted(grant: Grant, method: str) -> bool:
    if method in ("workbench.stage_results", "workbench.show_results", "workbench.restore_view"):
        return grant.control and grant.result_view
    if method.startswith("workbench."):
        return grant.control
    if method in ("terminology.lookup", "dialogue.context"):
        return grant.references
    if method in ("history.status", "history.cancel"):
        return grant.control or grant.propose
    if method in ("translation.propose", "history.request_undo"):
        return grant.propose
    return method in METHODS


class WorkbenchSession:
    """The launch owns operation IDs. A connection owns cursors, snapshots and row references."""

    def __init__(self, grant: Grant, port: WorkbenchPort, edits: ReviewPort | None, notify: Callable[[str], None]):
        self.grant = grant
        self.port = port
        self.edits = edits
        self._notify = notify
        self._context = None
        self._ready = False
        self._authenticated = False
        self._views = ViewOperations(port)
        self._requests = {}
        self._stored_bytes = 0
        self._delivered = 0

    def connected(self):
        self._authenticated = True
        self._notify("正在连接")

    def disconnected(self):
        self._authenticated = False
        self._ready = False
        self._views.disconnected()
        if self._context is not None:
            self._context.disconnect()
        self._notify("已断开（授权仍有效）")

    def close(self):
        self.grant.revoked.set()
        self._views.close()

    def _hello(self, check):
        if self._ready:
            raise WorkbenchError("ALREADY_CONNECTED", "本次连接已经完成握手。")
        self.port.verify(check)
        if self._context is None:
            self._context = LiveContext(self.grant, self.port)
        self.port.verify(check)
        self._ready = True
        self._notify("已连接")
        return {
            "version": list(VERSION),
            "app_version": __version__,
            "capabilities": sorted(name for name in METHODS if _permitted(self.grant, name)),
            "fields": sorted(ENTRY_FIELDS),
            "scope": self.grant.scope,
            "can_propose": self.grant.propose,
            "limits": {
                **Queries.limits,
                "max_frame": MAX_FRAME,
                "max_selection": MAX_PAGE_SIZE,
                "max_scopes": MAX_SCOPES,
                "max_captured_keys": MAX_CAPTURED_KEYS,
                "max_operations": _MAX_OPERATIONS,
                "max_request_bytes": _MAX_REQUEST_BYTES,
                "max_delivered_bytes": _MAX_DELIVERED,
                "grant_seconds": GRANT_SECONDS,
                "pipe_idle_seconds": PIPE_IDLE_SECONDS,
            },
        }

    def _reserve(self, identifier, method, params, size):
        if identifier in self._requests:
            if self._requests[identifier] != (method, params):
                raise WorkbenchError("OPERATION_CONFLICT", "操作 ID 已用于其他请求，请核对原操作。")
            return False
        if len(self._requests) >= _MAX_OPERATIONS or self._stored_bytes + size > _MAX_REQUEST_BYTES:
            raise WorkbenchError("LIMIT_EXCEEDED", "本次授权的操作记录已满，请先核对已有操作。")
        self._requests[identifier] = (method, params)
        self._stored_bytes += size
        return True

    def _operation(self, method, params, identifier, size, check):
        self.port.verify(check)
        first = identifier is not None and self._reserve(identifier, method, params, size)
        queries = self._context.queries
        if method.startswith("workbench."):
            return self._views.submit(identifier, method, params, self._context, check)
        if method in ("history.status", "history.cancel") and self._views.has(params["id"]):
            if method == "history.cancel":
                return self._views.cancel(params["id"], queries)
            return self._views.status(params["id"], queries)
        if not self.grant.propose or self.edits is None:
            deny()
        if method == "translation.propose":
            before = queries.before(params["scope_id"]) if first else {}
            return self.edits.propose(self.grant.id, identifier, before, params, self.grant.check, request_check=check)
        return self.edits.command(self.grant.id, identifier, method, params, self.grant.check, request_check=check)

    def _dispatch(self, request, size, check):
        if not self._authenticated or request["grant_id"] != self.grant.id:
            raise WorkbenchError("BINDING_EXPIRED", "请使用本次授权对应的工作台连接。")
        method, params = request["method"], request["params"]
        if method == "hello":
            return self._hello(check)
        if not self._ready:
            raise WorkbenchError("HANDSHAKE_REQUIRED", "请先协商协议和权限。")
        if not _permitted(self.grant, method):
            deny()
        if method == "context.snapshot":
            return self._context.snapshot(check)
        if method in ("context.capture_selection", "context.capture_filtered"):
            return self._context.capture(params, check)
        if method == "events.changes_since":
            return self._context.changes(params["cursor"], params["timeout_ms"], check)
        if method.startswith(("workbench.", "history.", "translation.")):
            return self._operation(method, params, request.get("operation_id"), size, check)
        try:
            return self._context.read(method, params, check)
        except WorkbenchError:
            if method in ("entries.scan", "entries.next", "entries.read"):
                self._context.invalidate_read()
            raise

    def handle(self, payload: bytes) -> bytes:
        request_id = ""
        try:
            request = decode_request(payload)
            request_id = request["request_id"]
            deadline = monotonic() + request["timeout_ms"] / 1000

            def check():
                self.grant.check()
                if monotonic() >= deadline:
                    raise WorkbenchError("TIMEOUT", "请求已超时，请核对状态后再操作。")

            check()
            result = self._dispatch(request, len(payload), check)
            try:
                response = encode_response(request_id, result)
                check()
            except WorkbenchError:
                if request["method"] in ("entries.scan", "entries.next", "entries.read"):
                    self._context.invalidate_read()
                    self._context.queries.discard_page(result)
                raise
            if request["method"].startswith(("entries.", "terminology.", "dialogue.")):
                self._delivered += len(response)
                if self._delivered > _MAX_DELIVERED:
                    self._context.queries.clear()
                    raise WorkbenchError("LIMIT_EXCEEDED", "本次授权读取量已满，请重新授权。")
            return response
        except WorkbenchError as error:
            return encode_response(request_id or error.request_id, error=error)
        except Exception as exc:
            # Even the exception message or EntryKey can contain project text.
            _LOG.error("Workbench API request failed (%s)", type(exc).__name__)
            error = WorkbenchError("INTERNAL_ERROR", "请求未正常完成，请在工作台核对状态。")
            return encode_response(request_id, error=error)
