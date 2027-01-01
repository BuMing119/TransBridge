# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bounded, rate-budgeted file API gateway for ordinary and categorized uploads."""

from collections import deque
from collections.abc import Mapping
from contextlib import contextmanager
from copy import copy
import hashlib
from itertools import batched
import json
from pathlib import PurePosixPath
import re
from threading import BoundedSemaphore, Event, Lock
from time import monotonic

import requests

from transbridge.application.categorized_upload.diagnostics import log_timing
from transbridge.application.file_upload import FileWriteResult
from transbridge.application.file_upload_diff import IncompleteUploadSnapshot
from transbridge.application.file_upload_renames import PartialRenameError
from transbridge.application.ports.paratranz import ExternalServiceCategory, ExternalServiceError
from transbridge.application.security.diagnostic_logging import diagnostic_credentials
from transbridge.application.sync_log.scope import event, failure, observe, step

from .api.paratranz_files_api import ParatranzFilesAPI
from .api.paratranz_strings_api import ParatranzStringsAPI
from .artifact_file_reads import ARTIFACT_FILE_THRESHOLD, ArtifactFileReads, IncompleteArtifactFields
from .file_transport import UploadCancellation, _complete_files, _file_path
from .paratranz_client import RetryPolicy


class RequestBudget:
    """One shared pacing budget per endpoint/credential, including reads/retries."""

    def __init__(self, interval=0.5, *, max_concurrent=5):
        if type(max_concurrent) is not int or not 1 <= max_concurrent <= 5:
            raise ValueError("文件请求并发上限必须为 1 到 5。")
        self.interval = interval
        self.max_concurrent = max_concurrent
        self._lock = Lock()
        self._next = {}
        self._active = {}

    @contextmanager
    def slot(self, key, cancellation):
        with self._lock:
            active = self._active.setdefault(key, BoundedSemaphore(self.max_concurrent))
        while not active.acquire(blocking=False):
            cancellation.raise_if_cancelled()
            cancellation.wait(0.1)
        try:
            self.acquire(key, cancellation)
            yield
        finally:
            active.release()

    def acquire(self, key, cancellation):
        while True:
            cancellation.raise_if_cancelled()
            with self._lock:
                now = monotonic()
                delay = self._next.get(key, now) - now
                if delay <= 0:
                    self._next[key] = now + self.interval
                    return
            cancellation.wait(delay)

    def defer(self, key, delay):
        """Retain an account's server cooldown even if its waiting task cancels."""
        with self._lock:
            self._next[key] = max(self._next.get(key, 0), monotonic() + delay)


_SHARED_BUDGET = RequestBudget()
_STRING_EDIT_ITEM_LIMIT = 1000
_TRANSFER_ROUTE = re.compile(r"/projects/\d+/(?:files(?:/\d+(?:/translation)?)?|strings)")


class FilePublicationGateway(ParatranzFilesAPI, ParatranzStringsAPI):
    """Read and write files within the shared request budget.

    ParaTranz OpenAPI 0.7.1 sets a shared quota of 480 requests/minute/user across
    devices and advises against concurrent bulk requests. This process paces file
    requests for the same account at 0.5 s intervals with up to five in flight by
    default. Other clients consume the same server quota. A 429 triggers bounded
    retries respecting Retry-After. Ambiguous POST failures are not replayed.
    """

    def __init__(self, config, *, cancel=None, status=None, session=None, budget=None, session_factory=None):
        super().__init__(config=config, session=session, retry_policy=RetryPolicy(max_attempts=1))
        self.cancellation = UploadCancellation(cancel or Event())
        self._budget = budget or _SHARED_BUDGET
        account = getattr(config, "user_id", None) or hashlib.sha256((config.token or "").encode()).hexdigest()
        self._budget_key = (config.base_url, account)
        self._status = status or (lambda _message: None)
        self._session_factory = session_factory or (requests.Session if session is None else None)
        self.max_workers = min(5, self._budget.max_concurrent) if self._session_factory is not None else 1
        self.admission = None
        self.on_global_failure = None

    def diagnostic_context(self):
        return diagnostic_credentials(self.config.token or "")

    def fork(self, *, admission=None, on_global_failure=None):
        """One independently owned HTTP session per file task, sharing account limits."""
        if self._session_factory is None:
            raise ValueError("并发文件传输需要独立的 session factory。")
        child = FilePublicationGateway(
            copy(self.config),
            session=self._session_factory(),
            budget=self._budget,
            session_factory=self._session_factory,
        )
        child.cancellation = self.cancellation
        child.admission = admission
        child.on_global_failure = on_global_failure
        return child

    def _request(self, method, endpoint, **kwargs):
        cancellation = kwargs.pop("cancellation", None) or self.cancellation
        admission = self.admission or cancellation
        for attempt in range(3):
            queued, started = monotonic(), None
            try:
                with self._budget.slot(self._budget_key, admission):
                    started = monotonic()
                    try:
                        # Admission owns cancellation before sending. A confirmed
                        # in-flight response must survive a late cancellation.
                        with step(method=method, attempt=attempt + 1):
                            result = super()._request(method, endpoint, cancellation=None, **kwargs)
                    except ExternalServiceError as exc:
                        if _TRANSFER_ROUTE.fullmatch(endpoint):
                            event("http_error", method=method, endpoint=endpoint, attempt=attempt + 1, **failure(exc))
                        _log_response(method, endpoint, attempt, queued, started, error=exc)
                        if exc.status != 429:
                            if exc.status in {401, 403} and self.on_global_failure is not None:
                                self.on_global_failure(exc)
                            raise
                        delay = exc.retry_after if exc.retry_after is not None else 2 ** (attempt + 1)
                        self._budget.defer(self._budget_key, delay)
                        if attempt == 2:
                            if self.on_global_failure is not None:
                                self.on_global_failure(exc)
                            raise
                        self._status(f"ParaTranz 请求限流，等待 {delay:g} 秒…")
                        waiting = monotonic()
                        try:
                            admission.wait(delay)
                            admission.raise_if_cancelled()
                        finally:
                            log_timing(
                                "file_rate_limit_wait",
                                method=method,
                                endpoint=endpoint,
                                attempt=attempt + 1,
                                requested_ms=round(delay * 1000),
                                elapsed_ms=round((monotonic() - waiting) * 1000),
                                outcome=(
                                    "cancelled"
                                    if cancellation.is_cancelled
                                    else "stopped"
                                    if getattr(admission, "is_stopped", False)
                                    else "completed"
                                ),
                            )
                    else:
                        _log_response(method, endpoint, attempt, queued, started, result=result)
                        return result
            except ExternalServiceError:
                if started is None:
                    log_timing(
                        "file_request_wait",
                        method=method,
                        endpoint=endpoint,
                        attempt=attempt + 1,
                        wait_ms=round((monotonic() - queued) * 1000),
                        outcome="cancelled",
                    )
                raise
        raise RuntimeError("unreachable rate-limit retry state")

    def _decode_response(self, response, **options):
        result = super()._decode_response(response, **options)
        _service_result(options["endpoint"], response.status_code, result)
        return result

    def inventory(self, project_id):
        files = _complete_files(self.list_files(project_id))
        result = {}
        ids = set()
        for file in files:
            path, file_id = _file_path(file), file.get("id")
            if path in result or type(file_id) is not int or file_id < 1 or file_id in ids:
                raise ValueError("云端文件列表存在重复路径或无效文件 ID。")
            result[path] = file_id
            ids.add(file_id)
        return result

    @contextmanager
    def force_comparison(self, project_id, inventory, selected_ids, *, progress=None):
        """Use the same fresh export and selected-file reader as project downloads."""
        if len(selected_ids) < ARTIFACT_FILE_THRESHOLD:
            yield None
            return
        archive = ArtifactFileReads(self.config)
        lock = Lock()

        def read(project_id, file_id):
            # The archive shares its cumulative read limit across upload workers.
            with lock:
                try:
                    return archive.get_file_translation(project_id, file_id)
                except IncompleteArtifactFields as exc:
                    raise IncompleteUploadSnapshot(str(exc)) from exc

        try:
            try:
                archive.prepare(project_id, inventory, selected_ids, cancellation=self.cancellation, progress=progress)
                comparison_reader = read
            except ExternalServiceError as exc:
                if exc.status != 403:
                    raise
                self.cancellation.raise_if_cancelled()
                if progress:
                    progress("无法使用新导出包，正在逐文件读取云端当前内容以比对上传。")
                comparison_reader = None
            yield comparison_reader
        finally:
            archive.close()

    def create(self, project_id, path, records):
        target = PurePosixPath(path)
        content = json.dumps(records, ensure_ascii=False, allow_nan=False).encode("utf-8")
        result = self.upload_file_bytes(
            project_id, target.name, content, path="" if str(target.parent) == "." else str(target.parent) + "/"
        )
        return _write_result(result, require_id=True)

    def update(self, project_id, file_id, path, records):
        content = json.dumps(records, ensure_ascii=False, allow_nan=False).encode("utf-8")
        result = self.update_file_bytes(project_id, file_id, PurePosixPath(path).name, content, incremental=True)
        return _write_result(result)

    def translate(self, project_id, file_id, path, records, *, force):
        items = tuple({field: record[field] for field in ("key", "translation", "stage")} for record in records)
        result = self.import_translations(project_id, file_id, PurePosixPath(path).name, items, force=force)
        return _write_result(result)

    def rename_keys(self, project_id, items):
        """Limit edits per request and subdivide a batch if its payload is too large."""
        if not items:
            return
        ids = [item["id"] for item in items]
        if any(type(value) is not int or value <= 0 for value in ids) or len(set(ids)) != len(ids):
            raise ValueError("排序码更新需要唯一且有效的云端词条 ID。")
        confirmed = set()
        pending = deque(batched(items, _STRING_EDIT_ITEM_LIMIT))
        try:
            while pending:
                part = pending.popleft()
                try:
                    with step(rename_ids=[item["id"] for item in part]):
                        result = self.batch_strings(project_id, "edit", items=list(part))
                except ExternalServiceError as exc:
                    if exc.status != 413 or len(part) < 2:
                        raise
                    middle = len(part) // 2
                    pending.appendleft(part[middle:])
                    pending.appendleft(part[:middle])
                    continue
                expected = {item["id"] for item in part}
                if isinstance(result, list) and all(type(value) is int for value in result):
                    returned = set(result)
                    if returned <= expected and len(returned) == len(result):
                        confirmed.update(returned)
                        if returned == expected:
                            continue
                raise ExternalServiceError(ExternalServiceCategory.INVALID_RESPONSE, "服务端未完整确认排序码更新。")
        except ExternalServiceError as exc:
            if confirmed:
                raise PartialRenameError(confirmed, exc) from exc
            raise


@observe
def _service_result(endpoint, status, result):
    """Keep write acknowledgements only. The reader logs the selected files' consumed rows."""
    if not _TRANSFER_ROUTE.fullmatch(endpoint):
        return
    fields = {}
    if endpoint.endswith("/strings") and isinstance(result, list):
        fields["returned_ids"] = [value for value in result if type(value) is int]
    if isinstance(result, Mapping):
        for key in ("file", "revision"):
            item = result.get(key, result if key == "file" else None)
            if isinstance(item, Mapping):
                fields[key] = {
                    field: item[field]
                    for field in ("id", "projectId", "fileId", "insert", "update", "delete", "total")
                    if type(item.get(field)) is int
                }
        if result.get("status") in ("hashMatched", "unchanged", "empty"):
            fields["status"] = result["status"]
    event("http_result", endpoint=endpoint, http_status=status, **fields)


def _log_response(method, endpoint, attempt, queued, started, *, result=None, error=None):
    finished = monotonic()
    status = result.get("status") if isinstance(result, Mapping) else None
    log_timing(
        "file_http_response",
        method=method,
        endpoint=endpoint,
        attempt=attempt + 1,
        wait_ms=round((started - queued) * 1000),
        elapsed_ms=round((finished - started) * 1000),
        total_ms=round((finished - queued) * 1000),
        outcome="success" if error is None else "cancelled" if error.category.value == "cancelled" else "failed",
        http_status=getattr(error, "status", None),
        error_category=getattr(getattr(error, "category", None), "value", None),
        status=status if isinstance(status, str) and status in {"hashMatched", "unchanged", "empty"} else None,
    )


def _write_result(payload, *, require_id=False):
    if not isinstance(payload, Mapping):
        raise ValueError("ParaTranz 未返回文件操作结果。")
    status = payload.get("status")
    if status == "empty":
        raise ValueError("ParaTranz 返回 empty，未导入任何内容。")
    if status in {"hashMatched", "unchanged"}:
        if require_id:
            raise ValueError("创建文件未返回新文件身份。")
        return FileWriteResult(status)
    file = payload.get("file", payload)
    file_id = file.get("id") if isinstance(file, Mapping) else None
    if type(file_id) is not int or file_id < 1:
        raise ValueError("ParaTranz 文件操作响应缺少有效文件 ID，结果待核实。")
    return FileWriteResult(file_id=file_id)
