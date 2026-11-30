from __future__ import annotations

from collections import deque
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from transbridge.application.ports.paratranz import (
    ExternalServiceCategory,
    ExternalServiceError,
)
from transbridge.application.tasks import CancellationToken, TaskCancelled
from transbridge.config.paratranz import ParatranzConfig
from transbridge.config.paratranz_credentials import UnavailableCredentialStore
from transbridge.paratranz import paratranz_client
from transbridge.paratranz.api.paratranz_export_api import ParatranzExportAPI
from transbridge.paratranz.api.paratranz_files_api import ParatranzFilesAPI
from transbridge.paratranz.paratranz_client import ParatranzClient, RetryCooldown, RetryPolicy
from transbridge.paratranz.project_catalog import ParaTranzCatalogKey, ParaTranzProjectCatalog
from transbridge.paratranz.service import ParaTranzService


class _Handler(BaseHTTPRequestHandler):
    responses: deque[dict]
    calls: list[dict]

    def do_GET(self) -> None:  # noqa: N802 - stdlib handler contract
        self._respond()

    def do_POST(self) -> None:  # noqa: N802 - stdlib handler contract
        self._respond()

    def _respond(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length else b""
        self.calls.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})
        item = self.responses.popleft() if self.responses else {"status": 500, "json": {}}
        if item.get("delay"):
            time.sleep(item["delay"])
        if item.get("disconnect"):
            self.connection.shutdown(socket.SHUT_RDWR)
            self.connection.close()
            return
        payload = item.get("body")
        if payload is None:
            payload = json.dumps(item.get("json", {})).encode()
        self.send_response(item.get("status", 200))
        self.send_header("Content-Type", "application/json")
        for key, value in item.get("headers", {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, format: str, *args) -> None:
        del format, args


@contextmanager
def _controlled_http(responses: list[dict]):
    handler = type(
        "ControlledHandler",
        (_Handler,),
        {"responses": deque(responses), "calls": []},
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", handler.calls
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _client(base_url: str, *, attempts: int = 4, timeout: float = 1, **options) -> ParatranzClient:
    config = ParatranzConfig(
        token="pt-typed-secret-0123456789",
        base_url=base_url,
        timeout=timeout,
        credential_store=UnavailableCredentialStore(),
        environment={},
    )
    return ParatranzClient(
        config=config,
        retry_policy=RetryPolicy(
            max_attempts=attempts,
            initial_backoff=0.01,
            maximum_backoff=0.05,
        ),
        **options,
    )


@pytest.mark.parametrize(
    ("status", "category"),
    [
        (401, ExternalServiceCategory.AUTHENTICATION),
        (403, ExternalServiceCategory.AUTHORIZATION),
        (404, ExternalServiceCategory.NOT_FOUND),
        (409, ExternalServiceCategory.CONFLICT),
        (429, ExternalServiceCategory.RATE_LIMITED),
        (503, ExternalServiceCategory.UNAVAILABLE),
    ],
)
def test_statuses_map_to_typed_secret_free_errors(status: int, category: ExternalServiceCategory) -> None:
    canary = "pt-typed-secret-0123456789"
    with _controlled_http([
        {
            "status": status,
            "headers": {"X-Request-ID": "remote-request-7", "Retry-After": "0.01"},
            "body": f'{{"token":"{canary}"}}'.encode(),
        }
    ]) as (base_url, calls):
        with pytest.raises(ExternalServiceError) as captured:
            _client(base_url, attempts=1)._request("GET", "/projects")

    error = captured.value
    assert error.category is category
    assert error.status == status
    assert error.request_id == "remote-request-7"
    assert canary not in str(error)
    assert len(calls) == 1


def test_get_retries_with_server_delay_and_correlation() -> None:
    with _controlled_http([
        {"status": 429, "headers": {"Retry-After": "0.08"}},
        {"status": 503},
        {"status": 200, "json": {"projects": []}},
    ]) as (base_url, calls):
        started = time.monotonic()
        result = _client(base_url)._request("GET", "/projects", expected_type=dict)
        elapsed = time.monotonic() - started

    assert result == {"projects": []}
    assert len(calls) == 3
    assert elapsed >= 0.08
    request_ids = {call["headers"]["X-Request-ID"] for call in calls}
    assert len(request_ids) == 1


@pytest.fixture
def retry_clock(monkeypatch):
    now = [0.0]
    waits = []

    def wait(seconds):
        now[0] += seconds
        waits.append(seconds)

    # 2025-01-01 00:00:00 UTC plus the monotonic time elapsed in each test.
    monkeypatch.setattr(
        paratranz_client,
        "time",
        SimpleNamespace(time=lambda: 1735689600 + now[0], monotonic=lambda: now[0], sleep=wait),
    )
    return waits


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("15", 15),
        ("Wed, 01 Jan 2025 00:00:15 GMT", 15),
        ("Tue, 31 Dec 2024 23:59:59 GMT", 0),
        ("invalid", 0.01),
        ("NaN", 0.01),
    ],
)
def test_retry_after_uses_numeric_or_http_date_before_retry(retry_clock, header, expected):
    notices = []
    with _controlled_http([{"status": 429, "headers": {"Retry-After": header}}, {"json": []}]) as (base_url, calls):
        result = _client(base_url, retry_wait=notices.append)._request("GET", "/projects")
    assert result == [] and len(calls) == 2
    assert retry_clock == notices == [expected]


def test_long_retry_after_preserves_original_429_and_deadline_across_clients(retry_clock):
    cooldown = RetryCooldown()
    notices = []
    with _controlled_http([
        {"status": 429, "headers": {"Retry-After": "999"}, "json": {"id": "original", "code": "quota"}},
        {"json": []},
    ]) as (base_url, calls):
        with pytest.raises(ExternalServiceError) as original:
            _client(base_url, cooldown=cooldown, retry_wait=notices.append)._request("GET", "/projects")
        assert original.value.status == 429 and original.value.request_id == "original"
        assert original.value.remote_code == "quota" and original.value.retry_after == 999
        assert "999" in str(original.value)
        paratranz_client.time.sleep(10)
        with pytest.raises(ExternalServiceError) as deferred:
            _client(base_url, cooldown=cooldown, retry_wait=notices.append)._request("GET", "/strings")
        assert deferred.value.retry_after == 989
        assert notices == [999, 989] and len(calls) == 1
        assert _client(base_url, cooldown=RetryCooldown())._request("GET", "/projects") == []
    assert len(calls) == 2 and retry_clock == [10]


def test_cancelled_read_keeps_remaining_cooldown_for_the_next_worker(retry_clock):
    cooldown = RetryCooldown()
    token = CancellationToken()
    notices = []
    with _controlled_http([{"status": 429, "headers": {"Retry-After": "12"}}, {"json": []}]) as (base_url, calls):
        with pytest.raises(TaskCancelled):
            _client(base_url, cooldown=cooldown, retry_wait=lambda _: token._cancel("cancelled"))._request(
                "GET", "/strings", cancellation=token
            )
        assert len(calls) == 1 and cooldown.remaining() == 12
        paratranz_client.time.sleep(3)
        assert _client(base_url, cooldown=cooldown, retry_wait=notices.append)._request("GET", "/strings") == []
    assert notices == [9] and retry_clock == [3, 9] and len(calls) == 2


def test_unsafe_write_is_not_replayed_on_429_but_retains_server_deadline(retry_clock):
    cooldown = RetryCooldown()
    with _controlled_http([{"status": 429, "headers": {"Retry-After": "15"}}, {"json": {}}]) as (base_url, calls):
        with pytest.raises(ExternalServiceError) as rejected:
            _client(base_url, cooldown=cooldown)._request("POST", "/strings")
    assert len(calls) == 1 and retry_clock == []
    assert rejected.value.status == 429 and cooldown.remaining() == 15


def test_non_idempotent_post_has_zero_retry() -> None:
    with _controlled_http([{"status": 503}, {"status": 200, "json": {"id": 1}}]) as (base_url, calls):
        with pytest.raises(ExternalServiceError) as captured:
            _client(base_url)._request("POST", "/projects", json={"name": "x"})

    assert captured.value.category is ExternalServiceCategory.UNAVAILABLE
    assert len(calls) == 1


def test_idempotency_key_allows_bounded_write_retry() -> None:
    with _controlled_http([{"status": 503}, {"status": 200, "json": {"id": 1}}]) as (base_url, calls):
        result = _client(base_url)._request(
            "POST",
            "/projects",
            json={"name": "x"},
            idempotency_key="operation-1",
            expected_type=dict,
        )

    assert result == {"id": 1}
    assert len(calls) == 2
    assert all(call["headers"]["Idempotency-Key"] == "operation-1" for call in calls)


def test_malformed_json_is_a_typed_non_retryable_error() -> None:
    with _controlled_http([{"status": 200, "body": b"{"}]) as (base_url, calls):
        with pytest.raises(ExternalServiceError) as captured:
            _client(base_url)._request("GET", "/projects")

    assert captured.value.category is ExternalServiceCategory.INVALID_RESPONSE
    assert len(calls) == 1


def test_timeout_and_disconnect_retry_only_to_bound() -> None:
    with _controlled_http([{"delay": 0.1}] * 3) as (base_url, calls):
        with pytest.raises(ExternalServiceError) as timeout_error:
            _client(base_url, attempts=2, timeout=0.02)._request("GET", "/projects")
        assert timeout_error.value.category is ExternalServiceCategory.TIMEOUT
        assert len(calls) == 2

    with _controlled_http([{"disconnect": True}] * 3) as (base_url, calls):
        with pytest.raises(ExternalServiceError) as transport_error:
            _client(base_url, attempts=2)._request("GET", "/projects")
        assert transport_error.value.category is ExternalServiceCategory.TRANSPORT
        assert len(calls) == 2


class _CancelAfterResponse:
    def __init__(self) -> None:
        self.checks = 0

    @property
    def is_cancelled(self) -> bool:
        return self.checks >= 2

    def wait(self, timeout: float | None = None) -> bool:
        del timeout
        return self.is_cancelled

    def raise_if_cancelled(self) -> None:
        self.checks += 1
        if self.checks >= 2:
            raise TaskCancelled("cancelled after response")


def test_cancellation_before_request_during_backoff_and_after_response() -> None:
    token = CancellationToken()
    token._cancel("before request")
    with _controlled_http([{"status": 200}]) as (base_url, calls):
        with pytest.raises(TaskCancelled):
            _client(base_url)._request("GET", "/projects", cancellation=token)
        assert calls == []

    token = CancellationToken()
    with _controlled_http([{"status": 429, "headers": {"Retry-After": "1"}}]) as (
        base_url,
        calls,
    ):
        timer = threading.Timer(0.02, token._cancel, args=("during backoff",))
        timer.start()
        started = time.monotonic()
        with pytest.raises(TaskCancelled):
            _client(base_url)._request("GET", "/projects", cancellation=token)
        timer.join(timeout=1)
        assert time.monotonic() - started < 0.3
        assert len(calls) == 1

    with _controlled_http([{"status": 200, "json": {"projects": []}}]) as (
        base_url,
        calls,
    ):
        with pytest.raises(TaskCancelled, match="after response"):
            _client(base_url)._request("GET", "/projects", cancellation=_CancelAfterResponse())
        assert len(calls) == 1


def test_service_reads_remote_file_revisions() -> None:
    history = MagicMock()
    history.list_file_revisions.return_value = {"results": [{"id": 3, "status": "success", "filename": "a.json"}]}
    service = ParaTranzService(MagicMock(), MagicMock(), history, MagicMock())

    revisions = service.list_upload_history(11, page=2)

    assert revisions[0].revision_id == 3
    history.list_file_revisions.assert_called_once_with(11, page=2, page_size=50, cancellation=None)


def test_bounded_entry_read_keeps_pagination_offsets_stable() -> None:
    strings = MagicMock()
    strings.list_strings.side_effect = [
        {"results": [{"id": index, "key": str(index), "original": "x"} for index in range(1, 801)]},
        {"results": [{"id": 801, "key": "801", "original": "x"}]},
    ]
    service = ParaTranzService(MagicMock(), strings, MagicMock(), MagicMock())

    entries = service.list_entries(7, limit=801)

    assert [entry.remote_id for entry in entries] == list(range(1, 802))
    assert [(c.kwargs["page"], c.kwargs["page_size"]) for c in strings.list_strings.call_args_list] == [
        (1, 800),
        (2, 800),
    ]


def test_project_catalog_reads_all_pages_and_isolates_cache_by_configuration() -> None:
    projects = MagicMock()
    strings = MagicMock()
    history = MagicMock()
    exports = MagicMock()
    first_page = [{"id": index + 1, "name": f"Project {index + 1}"} for index in range(200)]
    projects.list_projects.side_effect = [
        first_page,
        [{"id": 201, "name": "Project 201"}],
        [{"id": 9, "name": "Other"}],
    ]
    service = ParaTranzService(projects, strings, history, exports)
    times = iter((10.0, 10.1, 10.2, 10.3, 10.4))
    catalog = ParaTranzProjectCatalog(ttl_seconds=30, clock=lambda: next(times))
    first_key = ParaTranzCatalogKey("https://paratranz.cn/api", 7, 1)
    second_key = ParaTranzCatalogKey("https://example.test", 8, 2)

    first = catalog.list_my_projects(service, first_key)
    cached = catalog.list_my_projects(service, first_key)
    second = catalog.list_my_projects(service, second_key)

    assert len(first.projects) == 201
    assert cached is first
    assert [item.project_id for item in second.projects] == [9]
    assert projects.list_projects.call_count == 3
    assert projects.list_projects.call_args_list[0].kwargs["page"] == 1
    assert projects.list_projects.call_args_list[1].kwargs["page"] == 2
    assert all(call.kwargs["uid"] == "my" for call in projects.list_projects.call_args_list)


def test_binary_download_uses_typed_retry_and_cancellation_boundary(tmp_path) -> None:
    with _controlled_http([{"status": 503}, {"status": 200, "body": b"binary-artifact"}]) as (base_url, calls):
        config = _client(base_url).config
        api = ParatranzExportAPI(
            config=config,
            retry_policy=RetryPolicy(max_attempts=2, initial_backoff=0.01, maximum_backoff=0.01),
        )
        target = tmp_path / "artifact.zip"
        assert api.download_artifacts(7, str(target)) == str(target)
        assert target.read_bytes() == b"binary-artifact"
        assert len(calls) == 2

    token = CancellationToken()
    token._cancel("cancel binary download")
    with _controlled_http([{"status": 200, "body": b"never"}]) as (base_url, calls):
        config = _client(base_url).config
        with pytest.raises(TaskCancelled):
            ParatranzExportAPI(config=config).download_artifacts(7, str(tmp_path / "cancelled.zip"), cancellation=token)
        assert calls == []


def test_translation_upload_uses_typed_non_idempotent_boundary(tmp_path) -> None:
    upload = tmp_path / "upload.json"
    upload.write_text("[]", encoding="utf-8")
    with _controlled_http([{"status": 409}, {"status": 200, "json": {}}]) as (
        base_url,
        calls,
    ):
        config = _client(base_url).config
        with pytest.raises(ExternalServiceError) as captured:
            ParatranzFilesAPI(config=config).update_file_translation(7, 8, str(upload))
    assert captured.value.category is ExternalServiceCategory.CONFLICT
    assert len(calls) == 1
