"""Use separate synthetic API and CDN transports. No real downloads or accounts."""

from dataclasses import replace
from io import BytesIO
from pathlib import Path
import traceback
from zipfile import ZipFile

import pytest
import requests

from transbridge.application.nexus.contracts import FileVersion, ModPage, NexusError
from transbridge.application.nexus.downloads import WebDownloadRequired, file_page
from transbridge.nexus.client import NexusClient
from transbridge.nexus.downloads import NexusDownloader

SIGNED = "https://test.nexus-cdn.com/file?key=synthetic-secret&expires=1739492800"
NAME = "skyrimspecialedition-81.zip"
PAGE = ModPage(123, "Mod-2", "Example")


def _archive(member="Data/Test.esp"):
    with BytesIO() as data:
        with ZipFile(data, "w") as archive:
            archive.writestr(member, b"plugin")
        return data.getvalue()


DATA = _archive()
VERSION = FileVersion("file-2", "version-1234", "v2", game_scoped_id="81", size_in_bytes=len(DATA))


class API:
    def __init__(self):
        self.payload = {"links": [{"url": SIGNED}], "expires_at": "2099-01-01T22:31:00Z"}
        self.calls = []
        self.status = 200
        self.active = True

    def request(self, method, url, *, headers, **options):
        self.calls.append((method, url))
        assert headers["apikey"] == "test-key"
        assert not options["allow_redirects"]
        response = requests.Response()
        response.raw = BytesIO()
        response.status_code = self.status
        response.json = lambda: {"data": self.payload}
        return response


class CDN:
    def __init__(self):
        self.called = False
        self.closed = False
        self.content = DATA
        self.status = 200
        self.failure = None

    def get(self, url, *, headers, stream, timeout, allow_redirects):
        assert self.trust_env is False
        assert not allow_redirects and stream and timeout
        assert headers == {"Accept-Encoding": "identity"}
        assert url == SIGNED
        assert not self.called
        self.called = True
        if self.failure:
            raise self.failure
        response = requests.Response()
        response.raw = BytesIO()
        response.status_code = self.status
        response.iter_content = lambda chunk_size: iter((self.content[:10], b"", self.content[10:]))
        return response

    def close(self):
        self.closed = True


@pytest.fixture
def remote():
    api, cdn = API(), CDN()
    client = NexusClient("test-key", transport=api, is_current=lambda: api.active)
    return api, cdn, NexusDownloader(client, session_factory=lambda: cdn)


def test_direct_transfer_uses_game_scoped_id_and_publishes_only_complete_bytes(tmp_path, remote):
    api, cdn, downloader = remote
    sizes = []

    def progress(done, total):
        assert not (tmp_path / NAME).exists()
        sizes.append((done, total))

    path = downloader.download(VERSION, tmp_path, progress=progress)
    assert api.calls == [
        ("GET", "https://api.nexusmods.com/v3/games/skyrimspecialedition/mod-file-versions/81/download-link")
    ]
    assert cdn.closed
    assert path == tmp_path / NAME and path.read_bytes() == DATA
    assert sizes == [(10, len(DATA)), (len(DATA), len(DATA))]
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("status", [400, 403, 410, 451])
def test_website_fallback_is_official_and_never_uses_a_key(tmp_path, remote, status):
    api, cdn, downloader = remote
    api.status = status
    with pytest.raises(WebDownloadRequired) as caught:
        downloader.download(VERSION, tmp_path)
    assert caught.value.status == status
    assert "官网" in str(caught.value) and "本地文件" in str(caught.value)
    assert file_page(PAGE, VERSION) == "https://www.nexusmods.com/skyrimspecialedition/mods/123?tab=files&file_id=81"
    assert len(api.calls) == 1 and not cdn.called and not list(tmp_path.iterdir())
    with pytest.raises(NexusError):
        file_page(replace(PAGE, game_domain="other"), VERSION)


@pytest.mark.parametrize("bad_id", [None, "id?key=secret", "../0", "１２３"])
def test_invalid_download_number_cannot_become_a_query_or_path(tmp_path, remote, bad_id):
    api, cdn, downloader = remote
    version = replace(VERSION, game_scoped_id=bad_id)
    with pytest.raises(WebDownloadRequired):
        downloader.download(version, tmp_path)
    assert not api.calls and not cdn.called
    assert file_page(PAGE, version) == f"{PAGE.url}?tab=files"


@pytest.mark.parametrize(
    "url",
    [
        "http://origin.nexus-cdn.com/file",
        "https://origin.nexus-cdn.com.example.org/file",
        "https://origin.nexus-cdn.com@host.invalid/file",
        "https://cdn.invalid\\@origin.nexus-cdn.com/file",
        "https://cdn.invalid:83/file",
        "https://127.0.0.1/test",
        "https://[::1/test",
        None,
    ],
)
def test_never_fetch_an_unapproved_url(tmp_path, remote, url):
    api, cdn, downloader = remote
    api.payload["links"] = [{"url": url}]
    with pytest.raises(WebDownloadRequired):
        downloader.download(VERSION, tmp_path)
    assert not cdn.called and not list(tmp_path.iterdir())


@pytest.mark.parametrize("expiry", [None, "bad", "2020-01-01T12:00:00Z", "2099-01-01T12:00:00"])
def test_expired_or_unverifiable_authorization_stops_transfer(tmp_path, remote, expiry):
    api, cdn, downloader = remote
    api.payload["expires_at"] = expiry
    with pytest.raises(WebDownloadRequired):
        downloader.download(VERSION, tmp_path)
    assert not cdn.called and not list(tmp_path.iterdir())


@pytest.mark.parametrize("status", [206, 302, 403, 500])
def test_cdn_failure_and_redirect_leave_no_partial_file(tmp_path, remote, status):
    api, cdn, downloader = remote
    cdn.status = status
    with pytest.raises(NexusError) as caught:
        downloader.download(VERSION, tmp_path)
    assert caught.value.status == status
    assert len(api.calls) == 1 and cdn.closed and not list(tmp_path.iterdir())


@pytest.mark.parametrize("failure", [requests.Timeout, TimeoutError])
def test_network_failure_does_not_disclose_signed_url_in_traceback(tmp_path, remote, caplog, failure):
    _, cdn, downloader = remote
    cdn.failure = failure(f"GET {SIGNED}")
    with pytest.raises(NexusError) as caught:
        downloader.download(VERSION, tmp_path)
    trace = "".join(traceback.format_exception(caught.value))
    for token in ("synthetic-secret", "test-key", "1739492800"):
        assert token not in trace + caplog.text
    assert "Timeout" in trace
    assert caught.value.__context__ is None
    assert cdn.closed and not list(tmp_path.iterdir())


@pytest.mark.parametrize("broken", [DATA[:-1], DATA + b"x", b"!" * len(DATA), b"PK\x03\x04" + bytes(len(DATA) - 4)])
def test_short_oversized_or_invalid_transfer_never_reaches_migration(tmp_path, remote, broken):
    _, cdn, downloader = remote
    cdn.content = broken
    with pytest.raises(NexusError):
        downloader.download(VERSION, tmp_path)
    assert cdn.closed and not list(tmp_path.iterdir())


def test_unsafe_archive_rejected_before_publication(tmp_path, remote):
    _, cdn, downloader = remote
    cdn.content = _archive("../bad.esp")
    with pytest.raises(NexusError, match="安全"):
        downloader.download(replace(VERSION, size_in_bytes=len(cdn.content)), tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("action", ["cancel", "revoke"])
def test_cancel_or_account_change_during_transfer_discards_file(tmp_path, remote, action):
    api, cdn, downloader = remote
    cancel = False

    def progress(done, total):
        nonlocal cancel
        cancel = action == "cancel"
        api.active = action != "revoke"

    with pytest.raises(NexusError, match="取消|授权"):
        downloader.download(VERSION, tmp_path, cancelled=lambda: cancel, progress=progress)
    assert cdn.closed and not list(tmp_path.iterdir())


@pytest.mark.parametrize("before", [False, True])
def test_never_replace_existing_or_concurrent_download(tmp_path, remote, before):
    api, cdn, downloader = remote
    existing = tmp_path / NAME
    if before:
        existing.write_bytes(b"old")
    with pytest.raises(NexusError, match="已"):
        downloader.download(VERSION, tmp_path, progress=lambda *_: existing.write_bytes(b"old"))
    assert bool(api.calls) == cdn.called == (not before)
    assert existing.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [existing]


def test_insufficient_disk_space_aborts_before_link_request(tmp_path, remote, monkeypatch):
    api, cdn, downloader = remote
    original = Path.open

    def open_file(path, *args, **kwargs):
        if path.suffix == ".part":
            raise OSError(28, "Disk full")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_file)
    with pytest.raises(NexusError, match="磁盘"):
        downloader.download(VERSION, tmp_path)
    assert not api.calls and not cdn.called and not list(tmp_path.iterdir())
