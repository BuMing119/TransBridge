"""Synthetic v1 identity and v3 transport contract. No production credentials or network."""

import io
import json
import traceback

import pytest
import requests

from transbridge import __version__
from transbridge.application.nexus.contracts import NexusAccount, NexusError
from transbridge.application.security.diagnostic_logging import DiagnosticLogFormatter
from transbridge.bootstrap.nexus import build_nexus_client
from transbridge.nexus.client import NexusClient, check_page

KEY = "personal-test-canary"
SIGNED = "https://cdn.invalid/file?key=download-secret&expires=1739567890"


def response(payload=None, *, status=200, after=None):
    result = requests.Response()
    result.status_code = status
    result.raw = io.BytesIO(payload if isinstance(payload, bytes) else json.dumps(payload).encode())
    if after is not None:
        result.headers["Retry-After"] = after
    return result


class Transport:
    def __init__(self, *results):
        self.calls = []
        self.results = iter(results)

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        result = next(self.results)
        if isinstance(result, Exception):
            raise result
        return result


def test_official_account_projection_and_v3_headers():
    page = {"data": {"mods": [], "games": []}, "meta": {"page": 1, "page_size": 20, "total_count": 0}}
    transport = Transport(
        response({"user_id": 41, "name": "译者", "key": KEY, "email": "private@example.invalid"}),
        response(page),
    )
    client = build_nexus_client(KEY, transport=transport)
    assert not transport.calls
    account = client.validate()
    assert account == NexusAccount(41, "译者")
    assert KEY not in repr(account) + repr(client)
    assert client.request("GET", "/team-mods", params={"page": 1}) == page
    assert [url for _, url, _ in transport.calls] == [
        "https://api.nexusmods.com/v1/users/validate",
        "https://api.nexusmods.com/v3/team-mods",
    ]
    assert transport.calls[-1][2]["params"] == {"page": 1}
    for _, _, options in transport.calls:
        assert options["headers"]["Application-Name"] == "TransBridge"
        assert options["headers"]["Application-Version"] == __version__
        assert options["headers"]["apikey"] == KEY
        assert options["timeout"] and options["allow_redirects"] is False


@pytest.mark.parametrize(
    "payload",
    [
        {"user_id": True, "name": "译者"},
        {"user_id": 0, "name": "译者"},
        {"user_id": "41", "name": "译者"},
        {"id": 41, "name": "译者"},
        {"user_id": 41, "name": " "},
        {"user_id": 41, "name": KEY},
        {"user_id": 41, "name": SIGNED},
        {"user_id": 41, "name": "key%3Ddownload-secret"},
        {"user_id": 41, "name": "译者", "key": "other"},
        [41, "译者"],
    ],
)
def test_invalid_identity_is_not_a_login(payload):
    with pytest.raises(NexusError):
        NexusClient(KEY, transport=Transport(response(payload))).validate()


@pytest.mark.parametrize("key", ["", " ", "line\r\nAuthorization: x", "密钥"])
def test_invalid_header_never_leaves_client(key):
    transport = Transport()
    with pytest.raises(NexusError):
        NexusClient(key, transport=transport).validate()
    assert not transport.calls


@pytest.mark.parametrize(
    "path", [SIGNED, "//storage.invalid", "/../../v1", "/mods/0?key=secret", "/%2fother", "/mods\\file", "mods"]
)
def test_only_fixed_origin_relative_paths(path):
    transport = Transport()
    with pytest.raises(NexusError):
        NexusClient(KEY, transport=transport).request("GET", path)
    assert not transport.calls


@pytest.mark.parametrize("status", [302, 307, 400, 403, 404, 410, 422, 451])
def test_never_follow_redirect_or_quote_server_error(status):
    failure = response({"detail": KEY, "href": SIGNED}, status=status)
    failure.headers["Location"] = SIGNED
    transport = Transport(failure)
    with pytest.raises(NexusError) as raised:
        NexusClient(KEY, transport=transport).request("GET", "/mods/5")
    assert raised.value.status == status
    assert str(status) not in str(raised.value) and "请" in str(raised.value)
    assert KEY not in repr(raised.value) and "download-secret" not in repr(raised.value)
    assert len(transport.calls) == 1
    assert failure.raw.closed


def test_revocation_disables_current_generation():
    revoked = []
    transport = Transport(response({"message": "no access"}, status=401))
    client = build_nexus_client(KEY, transport=transport, on_unauthorized=lambda: revoked.append(1))
    with pytest.raises(NexusError) as raised:
        client.validate()
    assert raised.value.status == 401 and revoked == [1]
    assert "密钥" in str(raised.value) and "连接账号" in str(raised.value)
    with pytest.raises(NexusError):
        client.request("GET", "/team-mods")
    assert len(transport.calls) == 1


@pytest.mark.parametrize(("method", "path"), [("GET", "/team-mods"), ("POST", "/mods/batch")])
def test_stale_read_is_ignored_even_for_batch_queries(method, path):
    result = {"data": {"id": "101"}}
    transport = Transport(response(result))
    client = NexusClient(KEY, transport=transport, is_current=lambda: not transport.calls)
    with pytest.raises(NexusError):
        client.request(method, path)


def test_previously_submitted_write_returns_its_receipt_to_the_old_account():
    result = {"data": {"id": "101"}}
    transport = Transport(response(result, status=201))
    client = NexusClient(KEY, transport=transport, is_current=lambda: not transport.calls)
    assert client.request("POST", "/mod-files", json={}) == result
    with pytest.raises(NexusError):
        client.request("POST", "/mods/5/changelogs", json={})
    assert len(transport.calls) == 1


def test_read_backoff_respects_retry_after():
    delays = []
    transport = Transport(
        requests.Timeout(),
        response(status=429, after="2"),
        response({"data": {"versions": []}}),
    )
    client = NexusClient(KEY, transport=transport, wait=delays.append)
    assert client.request("GET", "/mod-files/1/versions")["data"] == {"versions": []}
    assert delays == [0.25, 2]


def test_read_retry_stops_on_disconnect():
    delays = []
    transport = Transport(response(status=503))
    client = NexusClient(KEY, transport=transport, wait=delays.append, is_current=lambda: not delays)
    with pytest.raises(NexusError):
        client.validate()
    assert len(transport.calls) == 1


def test_long_rate_limit_surfaces_deadline_instead_of_polling():
    transport = Transport(response(status=429, after="3600"))
    with pytest.raises(NexusError) as raised:
        NexusClient(KEY, transport=transport).request("GET", "/team-mods")
    assert raised.value.status == 429 and raised.value.retry_after == 3600
    assert "3600" in str(raised.value)


def test_read_has_bounded_retries_and_chains_local_cause():
    original = requests.Timeout("read timed out")
    transport = Transport(requests.Timeout(), response(status=503, after="bad"), original)
    delays = []
    with pytest.raises(NexusError) as raised:
        NexusClient(KEY, transport=transport, wait=delays.append).request("GET", "/team-mods")
    assert raised.value.__cause__ is original
    assert delays == [0.25, 0.5]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/uploads"),
        ("POST", "/mod-files/1/versions"),
        ("POST", "/mods/1/changelogs"),
        ("PATCH", "/mods/1"),
        ("GET", "/games/skyrimspecialedition/mod-file-versions/1/download-link"),
    ],
)
def test_no_automatic_replay_of_side_effecting_requests(method, path):
    for failure in (requests.Timeout(), response(status=503), response(status=429, after="1")):
        transport = Transport(failure)
        with pytest.raises(NexusError):
            NexusClient(KEY, transport=transport).request(method, path)
        assert len(transport.calls) == 1


def test_patch_requires_documented_success_not_an_unexpected_body():
    transport = Transport(response(status=204), response({"data": {}}))
    client = NexusClient(KEY, transport=transport)
    assert client.request("PATCH", "/mods/1", json={"summary": "new"}) == {}
    assert transport.calls[0][2]["json"] == {"summary": "new"}
    with pytest.raises(NexusError):
        client.request("PATCH", "/mods/1", json={"summary": "newer"})


@pytest.mark.parametrize("payload", [b"invalid JSON", {}, {"data": True}, [], 1])
def test_unexpected_json_never_confirms_a_write(payload):
    with pytest.raises(NexusError, match="官网") as error:
        NexusClient(KEY, transport=Transport(response(payload))).request("POST", "/mod-files")
    assert "JSON" not in str(error.value)


@pytest.mark.parametrize(
    "data",
    [
        {"mods": [{"name": f"echo {KEY}"}]},
        {"presigned_url": f"https://example.s3.amazonaws.com/object?key={KEY.replace('-', '%2D')}"},
    ],
)
def test_v3_cannot_forward_the_api_key_to_a_storage_host_or_a_release_record(data):
    with pytest.raises(NexusError) as error:
        NexusClient(KEY, transport=Transport(response({"data": data}))).request("POST", "/uploads")
    assert KEY not in str(error.value)


@pytest.mark.parametrize("detail", [f"header: {KEY}", SIGNED, "key=download-secret&expires=1739567890"])
def test_credential_and_signed_link_not_in_diagnostics(detail):
    transport = Transport(requests.Timeout(detail))
    with pytest.raises(NexusError) as raised:
        NexusClient(KEY, transport=transport).request("POST", "/uploads")
    error = raised.value
    assert error.__cause__ is not None and "Timeout" in str(error.__cause__)
    formatted = DiagnosticLogFormatter().formatException((NexusError, error, error.__traceback__))
    rendered = formatted + "".join(traceback.format_exception(error))
    for canary in (KEY, "download-secret", "1739567890"):
        assert canary not in rendered


def test_pagination_requires_complete_consistent_metadata():
    first = {"meta": {"page": 1, "page_size": 2, "total_count": 3}}
    second = {"meta": {"page": 2, "page_size": 2, "total_count": 3}}
    total = check_page(first, page=1, page_size=2, received=2)
    assert check_page(second, page=2, page_size=2, received=1, previous_total=total) == 3
    for payload in ({}, first, {"meta": {"page": 2, "page_size": 2, "total_count": 4}}):
        with pytest.raises(NexusError):
            check_page(payload, page=2, page_size=2, received=1, previous_total=total)
    with pytest.raises(NexusError):
        check_page(first, page=1, page_size=2, received=1)
