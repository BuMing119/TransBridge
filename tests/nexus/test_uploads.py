"""Synthetic upload sessions and storage. No network or account required."""

from base64 import b64encode
import hashlib
import io
import traceback
from xml.etree import ElementTree as ET

import pytest
import requests

from transbridge.application.nexus.contracts import NexusAccount, NexusError
from transbridge.application.tasks import TaskCancelled
from transbridge.nexus import uploads
from transbridge.nexus.publishing import NexusPublisher

MIB = 1024 * 1024
UPLOAD = "aaca70fe-1379-4cec-9f31-368248309810"
ACCOUNT = NexusAccount(16, "测试账号")
SIGNED = "https://bucket.s3.eu-west-1.amazonaws.com/file?X-Amz-Signature=synthetic-secret"
SESSION = {"id": UPLOAD, "user": {"id": "16"}, "state": "created"}
MULTIPART = {
    "part_size_bytes": 60 * MIB,
    "part_presigned_urls": [SIGNED + "&partNumber=1", SIGNED + "&partNumber=2"],
    "complete_presigned_url": SIGNED + "&complete",
}


class API:
    def __init__(self):
        self.calls = []
        self.active = True
        self.session = {"presigned_url": SIGNED, **MULTIPART}
        self.poll = {"state": "available"}

    def ensure_current(self):
        if not self.active:
            raise NexusError("授权已撤销")

    def request(self, method, path, *, json=None):
        self.ensure_current()
        self.calls.append((method, path, json))
        if method == "GET":
            return {"data": {**SESSION, **self.poll}}
        if path.endswith("/finalise"):
            return {"data": SESSION}
        return {"data": {**SESSION, **self.session}}


class Storage:
    def __init__(self):
        self.calls = []
        self.complete = b'<CompleteMultipartUploadResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"/>'
        self.status = 200
        self.etag = True
        self.digest = hashlib.md5(usedforsecurity=False)

    def __call__(self, method, url, *, headers, data, allow_redirects, timeout, stream):
        assert not allow_redirects and timeout and stream
        assert not {"apikey", "authorization", "cookie"} & {key.lower() for key in headers}
        result = requests.Response()
        result.status_code = self.status
        if method == "PUT":
            assert requests.Request(method, url, data=data).prepare().headers["Content-Length"] == str(len(data))
            self.calls.append((method, url, headers, len(data)))
            for block in data:
                assert 0 < len(block) <= MIB
                self.digest.update(block)
            if self.etag:
                result.headers["ETag"] = f'"ETag-{len(self.calls)}"'
            result.raw = io.BytesIO()
        else:
            self.calls.append((method, url, headers, data))
            result.raw = io.BytesIO(self.complete)
        return result


@pytest.fixture
def archive(tmp_path):
    path = tmp_path / "本地名称.zip"
    path.write_bytes(b"synthetic archive")
    return path


def send(api, storage, archive, **callbacks):
    options = {
        "filename": "Chinese Patch.zip",
        "on_created": lambda upload_id: None,
        "progress": lambda stage, done, total: None,
        "cancelled": lambda: False,
    }
    return NexusPublisher(api, ACCOUNT, storage=storage).upload(archive, **(options | callbacks))


@pytest.mark.parametrize("size", [100 * MIB - 1, 100 * MIB, 100 * MIB + 1])
@pytest.mark.slow
def test_boundary_md5_and_multipart_stream(archive, size):
    api, storage = API(), Storage()
    with archive.open("r+b") as output:
        output.truncate(size)
    receipts, steps = [], []
    result = send(
        api,
        storage,
        archive,
        on_created=receipts.append,
        progress=lambda *args: steps.append(args),
    )
    assert result == UPLOAD
    assert receipts == [UPLOAD]
    assert steps[0] == ("准备上传", 0, size)
    assert steps[-2:] == [("上传汉化包", size, size), ("等待 Nexus Mods 处理汉化包", size, size)]
    assert api.calls[1:] == [("POST", f"/uploads/{UPLOAD}/finalise", None), ("GET", f"/uploads/{UPLOAD}", None)]
    params = {"size_bytes": size, "filename": "Chinese Patch.zip"}
    if size <= 100 * MIB:
        assert api.calls[0] == ("POST", "/uploads", params | {"md5": storage.digest.hexdigest()})
        assert storage.calls == [
            (
                "PUT",
                SIGNED,
                {
                    "Content-Disposition": 'attachment; filename="Chinese Patch.zip"',
                    "Content-MD5": b64encode(storage.digest.digest()).decode(),
                },
                size,
            )
        ]
    else:
        assert api.calls[0] == ("POST", "/uploads/multipart", params)
        first, second, complete = storage.calls
        assert first == ("PUT", MULTIPART["part_presigned_urls"][0], {}, 60 * MIB)
        assert second == ("PUT", MULTIPART["part_presigned_urls"][1], {}, 40 * MIB + 1)
        assert complete[:3] == ("POST", MULTIPART["complete_presigned_url"], {"Content-Type": "application/xml"})
        root = ET.fromstring(complete[3])
        assert root.tag == "CompleteMultipartUpload"
        assert [(part.findtext("PartNumber"), part.findtext("ETag")) for part in root.findall("Part")] == [
            ("1", '"ETag-1"'),
            ("2", '"ETag-2"'),
        ]


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1/?secret",
        "https://s3.amazonaws.com.invalid/path?secret",
        "https://u:p@s3.amazonaws.com/file?secret",
        "http://s3.amazonaws.com/?secret",
        "https://s3.amazonaws.com:8080/file?secret",
        "https://example.invalid\\@s3.amazonaws.com/file?secret",
        "https://s3.amazonaws.com/file",
    ],
)
def test_untrusted_signature_never_receives_body(archive, url):
    api, storage = API(), Storage()
    api.session["presigned_url"] = url
    with pytest.raises(NexusError) as error:
        send(api, storage, archive)
    assert not storage.calls and len(api.calls) == 1
    assert "停止上传" in str(error.value) and "发布记录" in str(error.value)
    assert "secret" not in "".join(traceback.format_exception(error.value))


def test_isolated_default_request_and_safe_timeout(archive, monkeypatch):
    api = API()

    def timeout(session, method, url, **options):
        assert session.trust_env is False and not session.auth and not session.cookies
        assert method == "PUT" and not options["allow_redirects"]
        raise requests.Timeout(url)

    monkeypatch.setattr(requests.Session, "request", timeout)
    with pytest.raises(NexusError) as error:
        send(api, None, archive)
    assert len(api.calls) == 1
    assert "synthetic-secret" not in "".join(traceback.format_exception(error.value))
    assert "Timeout" in str(error.value.__cause__)


@pytest.mark.parametrize("filename", ["handmade.esp", 'name"bad.zip', "injection\r\nAuthorization.zip", "../other.7z"])
def test_invalid_header_or_format_does_not_create_session(archive, filename):
    api, storage = API(), Storage()
    with pytest.raises(NexusError):
        send(api, storage, archive, filename=filename)
    assert not api.calls and not storage.calls


@pytest.mark.parametrize(
    "invalid",
    [{"id": "not-a-session"}, {"state": "available"}, {"state": "failed"}, {"user": {"id": "99"}}],
)
def test_invalid_creation_receipt_not_reused_for_recovery(archive, invalid):
    api, storage, receipts = API(), Storage(), []
    api.session.update(invalid)
    with pytest.raises(NexusError):
        send(api, storage, archive, on_created=receipts.append)
    assert len(api.calls) == 1
    assert not receipts and not storage.calls


@pytest.mark.parametrize("status", [307, 403, 503])
def test_redirect_expired_signature_and_error_not_retried(archive, status):
    api, storage = API(), Storage()
    storage.status = status
    with pytest.raises(NexusError) as error:
        send(api, storage, archive)
    assert len(api.calls) == len(storage.calls) == 1
    assert error.value.status == status


def test_journal_failure_or_revocation_stops_before_transfer(archive):
    api, storage = API(), Storage()

    def refuse(upload_id):
        raise OSError("journal full")

    with pytest.raises(OSError, match="journal full"):
        send(api, storage, archive, on_created=refuse)
    with pytest.raises(NexusError, match="撤销"):
        send(api, storage, archive, on_created=lambda _: setattr(api, "active", False))
    assert not storage.calls


def test_cancel_before_or_during_stream_does_not_finalise(archive, monkeypatch):
    api, storage = API(), Storage()
    with pytest.raises(TaskCancelled):
        send(api, storage, archive, cancelled=lambda: True)
    assert not api.calls
    monkeypatch.setattr(uploads, "_BLOCK", 2)
    sent = []
    with pytest.raises(TaskCancelled):
        send(api, storage, archive, cancelled=lambda: any(sent), progress=lambda stage, done, size: sent.append(done))
    assert sent == [0, 2]
    assert len(storage.calls) == len(api.calls) == 1


@pytest.mark.parametrize(
    "poll",
    [{"id": "unexpected"}, {"state": "failed"}, {"state": "created"}, {"state": "unknown"}, {"user": {"id": "121"}}],
)
def test_result_requires_matching_available_session(archive, poll, monkeypatch):
    api, storage = API(), Storage()
    api.poll = poll
    monkeypatch.setattr(uploads, "_POLL_ATTEMPTS", 1)
    with pytest.raises(NexusError):
        send(api, storage, archive)
    assert api.calls[-1] == ("GET", f"/uploads/{UPLOAD}", None)


def test_revoked_after_finalise_does_not_report_rejected_write(archive):
    class Revoked(API):
        def request(self, method, path, *, json=None):
            receipt = super().request(method, path, json=json)
            if path.endswith("/finalise"):
                self.active = False
            return receipt

        def ensure_current(self):
            if not self.active:
                raise NexusError("授权已撤销", status=401)

    api = Revoked()
    with pytest.raises(NexusError) as error:
        send(api, Storage(), archive)
    assert error.value.status is None
    assert error.value.__cause__.status == 401
    assert "已上传" in str(error.value) and "已发布" not in str(error.value)
    assert api.calls[-1] == ("POST", f"/uploads/{UPLOAD}/finalise", None)


@pytest.mark.parametrize("invalid", ["missing_part", "bad_length", "missing_etag", "error_in_200", "broken_xml"])
def test_bad_multipart_data_never_finalised(archive, invalid, monkeypatch):
    api, storage = API(), Storage()
    monkeypatch.setattr(uploads, "SINGLE_PART_LIMIT", 4)
    api.session["part_size_bytes"] = 10
    if invalid == "missing_part":
        api.session["part_presigned_urls"] = [SIGNED]
    elif invalid == "bad_length":
        api.session["part_size_bytes"] = 0
    elif invalid == "missing_etag":
        storage.etag = False
    elif invalid == "error_in_200":
        storage.complete = b"<Error><Code>BadDigest</Code></Error>"
    else:
        storage.complete = b"<Incomplete"
    with pytest.raises(NexusError, match="发布记录") as error:
        send(api, storage, archive)
    assert all(term not in str(error.value) for term in ("ETag", "回执", "分片"))
    assert len(api.calls) == 1
    if invalid in {"missing_part", "bad_length"}:
        assert not storage.calls
    elif invalid == "missing_etag":
        assert len(storage.calls) == 1
    else:
        assert storage.calls[-1][0] == "POST"
