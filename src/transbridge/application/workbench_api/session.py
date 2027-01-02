# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Explicit command routing on the transport worker, with one active script per launch."""

from collections.abc import Callable
import json
import logging
from time import monotonic

from transbridge import __version__
from transbridge.sdk.protocol import (
    ENTRY_FIELDS,
    MAX_FRAME,
    MAX_PAGE_SIZE,
    MAX_TASK_BYTES,
    MAX_TASK_DEPTH,
    METHODS,
    PIPE_IDLE_SECONDS,
    TASK_METHODS,
    VERSION,
    WorkbenchError,
    decode_request,
    encode_response,
)

from .live_context import LiveContext
from .ports import EditPort, TaskPort, WorkbenchPort
from .queries import Queries
from .scopes import MAX_CAPTURED_KEYS, MAX_SCOPES, Grant
from .view_operations import ViewOperations

_LOG = logging.getLogger(__name__)
_MAX_OPERATIONS = 2048
_MAX_REQUEST_BYTES = 16 * 1024 * 1024
_MAX_DELIVERED = 128 * 1024 * 1024


class WorkbenchSession:
    """The launch owns operation IDs. A connection owns cursors, snapshots and row references."""

    def __init__(
        self,
        grant: Grant,
        port: WorkbenchPort,
        edits: EditPort | None,
        notify: Callable[[str], None],
        *,
        tasks: TaskPort | None = None,
        on_use: Callable[[], None] | None = None,
    ):
        self.grant = grant
        self.port = port
        self.edits = edits
        self._tasks = tasks
        self._on_use = on_use
        self._notify = notify
        self._context = LiveContext(port)
        self._capabilities = METHODS
        if not grant.result_view:
            self._capabilities -= {"workbench.stage_results", "workbench.show_results", "workbench.restore_view"}
        if edits is None:
            self._capabilities -= {"translation.apply", "history.undo"}
        if tasks is None:
            self._capabilities -= TASK_METHODS
        self._ready = False
        self._authenticated = False
        self._views = ViewOperations(port)
        self._epoch = grant.epoch
        self._observed_target = None
        self._requests = {}
        self._stored_bytes = 0
        self._delivered = 0

    def connected(self):
        self._authenticated = True
        self._notify("正在连接")

    def disconnected(self):
        self._observed_target = None
        self._authenticated = False
        self._ready = False
        self._views.disconnected()
        self._context.disconnect()
        self._notify("已断开（授权仍有效）")

    def close(self):
        self.grant.revoked.set()
        self._views.close()

    def _hello(self, check):
        if self._ready:
            raise WorkbenchError("ALREADY_CONNECTED", "本次连接已经完成握手。")
        if not self.grant.window_bound:
            self.port.verify(check)
        self._ready = True
        self._notify("已连接")
        task_limits = {"max_task_bytes": MAX_TASK_BYTES, "max_task_depth": MAX_TASK_DEPTH}
        return {
            "version": list(VERSION),
            "app_version": __version__,
            "capabilities": sorted(self._capabilities),
            "fields": sorted(ENTRY_FIELDS),
            "scope": "window" if self.grant.window_bound else "source",
            "can_edit": self.edits is not None,
            "limits": {
                **Queries.limits,
                **(task_limits if self._tasks is not None else {}),
                "max_frame": MAX_FRAME,
                "max_selection": MAX_PAGE_SIZE,
                "max_scopes": MAX_SCOPES,
                "max_captured_keys": MAX_CAPTURED_KEYS,
                "max_operations": _MAX_OPERATIONS,
                "max_request_bytes": _MAX_REQUEST_BYTES,
                "max_delivered_bytes": _MAX_DELIVERED,
                "pipe_idle_seconds": PIPE_IDLE_SECONDS,
            },
        }

    def _reserve(self, identifier, method, params, size, request_id):
        if method == "tasks.start":
            # Preserve the JSON types of action arguments (True == 1 in Python) and detach from the task runner.
            params = json.dumps(params, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        elif method not in TASK_METHODS:
            params = self._epoch, params
        if identifier in self._requests:
            if self._requests[identifier][:2] != (method, params):
                raise WorkbenchError("OPERATION_CONFLICT", "操作 ID 已用于其他请求。")
            return False
        if len(self._requests) >= _MAX_OPERATIONS or self._stored_bytes + size > _MAX_REQUEST_BYTES:
            raise WorkbenchError("LIMIT_EXCEEDED", "本次授权的操作记录已满。")
        self._requests[identifier] = (method, params, request_id)
        self._stored_bytes += size
        return True

    def _verify_receipt_request(self, method, params):
        # A lost reply might have rejected reuse of another operation's ID.
        # A new script connection can verify only the request that reserved it.
        original = self._requests.get(params["id"])
        if original is None or original[2] != params["start_request_id"]:
            raise WorkbenchError("UNCONFIRMED_START", "操作回执与原始请求不匹配。")
        original_method, request, _ = original
        if method == "tasks.status" and original_method == "tasks.start":
            return
        if method == "history.status" and original_method in {"translation.apply", "history.undo"}:
            if request[0] != self._epoch:
                raise WorkbenchError("TARGET_CHANGED", "操作回执属于之前的工作台目标。")
            return
        raise WorkbenchError("UNCONFIRMED_START", "操作回执与原始请求不匹配。")

    def _operation(self, method, params, identifier, size, check, request_id):
        if method not in ("tasks.status", "tasks.cancel"):
            self.port.verify(check)
        first = identifier is not None and self._reserve(identifier, method, params, size, request_id)
        if method in TASK_METHODS:
            if method == "tasks.status" and "start_request_id" in params:
                params = {"id": params["id"]}
            if method == "tasks.start" and not first:
                # The original targets may have expired. Never resolve a retry against another view.
                method, params, identifier = "tasks.status", {"id": identifier}, None
            options = {}
            if method == "tasks.start" and ("refs" in params["params"] or "scope" in params["params"]):
                options["keys"] = self._task_keys(params["params"], check)
            return self._tasks.handle(
                self.grant.owner_id, method, params, identifier, self.grant.check, check, **options
            )
        queries = self._context.queries
        if method.startswith("workbench."):
            return self._views.submit(identifier, method, params, self._context, check)
        if method in ("history.status", "history.cancel") and self._views.has(params["id"]):
            if method == "history.cancel":
                return self._views.cancel(params["id"], queries)
            return self._views.status(params["id"], queries)
        if self.edits is None:
            raise WorkbenchError("OPERATION_NOT_FOUND", "本次连接下找不到目标操作。")
        if method == "translation.apply":
            before = queries.before(params["scope_id"]) if first else {}
            return self.edits.apply(
                self.grant.owner_id, identifier, before, params, self.grant.check, request_check=check
            )
        return self.edits.command(
            self.grant.owner_id, identifier, method, params, self.grant.check, request_check=check
        )

    def _task_keys(self, args, check):
        if "refs" in args:
            refs = args["refs"]
            if not isinstance(refs, list) or not refs or "scope" in args or not all(isinstance(r, str) for r in refs):
                raise WorkbenchError("INVALID_ARGUMENT", "词条引用列表必须非空且不能与范围参数同时指定。")
            return tuple(self._context.queries.resolve(ref) for ref in refs)
        scope = args["scope"]
        if scope in ("selection", "launch", "filtered"):
            return tuple(self.port.keys(scope, check, wait_for_query=True))
        return None

    def _sync_source(self, epoch):
        if self._epoch != epoch:
            self._context.disconnect()
            self._views.disconnected()
            self._views.close()
            self._views = ViewOperations(self.port)
            self._epoch = epoch

    def _dispatch(self, request, size, check):
        if not self._authenticated or request["grant_id"] != self.grant.id:
            raise WorkbenchError("BINDING_EXPIRED", "当前连接与工作台授权不匹配。")
        method, params = request["method"], request["params"]
        if method == "hello":
            return self._hello(check)
        if not self._ready:
            raise WorkbenchError("HANDSHAKE_REQUIRED", "连接尚未完成协议握手。")
        if self._on_use is not None and method != "context.snapshot":
            self._on_use()
            self._on_use = None
        if method not in self._capabilities or (params.get("for_edit") and self.edits is None):
            raise WorkbenchError("SCOPE_DENIED", "当前工作台不支持此操作。")
        if method == "context.snapshot":
            target = self.grant.target_id
            data = self._context.snapshot(check)
            if self.grant.window_bound:
                data["target_id"] = target
            return data
        receipt_lookup = method in ("tasks.status", "history.status") and "start_request_id" in params
        if receipt_lookup:
            self._verify_receipt_request(method, params)
        if method not in TASK_METHODS and self.grant.window_bound:
            if (
                not receipt_lookup
                and self.grant.owner_id != self.grant.id
                and self._observed_target != self.grant.target_id
            ):
                raise WorkbenchError("TARGET_CHANGED", "工作台目标已改变，当前连接尚未读取新目标的快照。")
            if not self.grant.binding.project_id:
                raise WorkbenchError("PROJECT_REQUIRED", "当前窗口未打开本地工程。")
            if not self.grant.binding.available:
                raise WorkbenchError("UNAVAILABLE", "当前工程视图不可用。")
            if not self.grant.binding.source_id and method.startswith(("entries.", "terminology.", "dialogue.")):
                raise WorkbenchError("SOURCE_REQUIRED", "当前工程未打开来源。")
        if method in ("context.capture_selection", "context.capture_filtered"):
            return self._context.capture(params, check)
        if method == "events.changes_since":
            return self._context.changes(params["cursor"], params["timeout_ms"], check)
        if method in TASK_METHODS or method.startswith(("workbench.", "history.", "translation.")):
            return self._operation(method, params, request.get("operation_id"), size, check, request["request_id"])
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
            epoch = self.grant.epoch
            owner = self.grant.owner_id
            follows_task = request["method"] in ("tasks.status", "tasks.cancel") or (
                request["method"] == "hello" and self.grant.window_bound
            )

            def check():
                if follows_task:
                    self.grant.check()
                else:
                    self.grant.check_source(epoch)
                if monotonic() >= deadline:
                    raise WorkbenchError("TIMEOUT", "请求已超时，未确认执行结果。")

            check()
            self._sync_source(epoch)
            result = self._dispatch(request, len(payload), check)
            if request["method"] == "tasks.start":
                # An accepted switch may already have advanced the target before its receipt is encoded.
                follows_task = True
            try:
                response = encode_response(request_id, result)
                check()
                if follows_task and request["method"] != "hello" and owner != self.grant.owner_id:
                    # A queued status result can outlive its owner during JSON serialization.
                    # Only the navigation command may deliver its receipt into the new visit.
                    self._tasks.verify_receipt(result)
                if request["method"] == "context.snapshot" and self.grant.window_bound:
                    self._observed_target = result["target_id"]
            except WorkbenchError:
                if request["method"] in ("entries.scan", "entries.next", "entries.read"):
                    self._context.invalidate_read()
                    self._context.queries.discard_page(result)
                raise
            if request["method"].startswith(("entries.", "terminology.", "dialogue.")):
                self._delivered += len(response)
                if self._delivered > _MAX_DELIVERED:
                    self._context.queries.clear()
                    raise WorkbenchError("LIMIT_EXCEEDED", "本次连接的读取量已达上限。")
            return response
        except WorkbenchError as error:
            return encode_response(request_id or error.request_id, error=error)
        except Exception as exc:
            # Even the exception message or EntryKey can contain project text.
            _LOG.error("Workbench API request failed (%s)", type(exc).__name__)
            error = WorkbenchError("INTERNAL_ERROR", "请求异常，执行结果未知。")
            return encode_response(request_id, error=error)
