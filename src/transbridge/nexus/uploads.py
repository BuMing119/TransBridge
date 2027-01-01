# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Nexus upload sessions and isolated, one-shot storage transfers."""

from base64 import b64encode
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import time
from typing import BinaryIO
from urllib.parse import urlsplit
from uuid import UUID
from xml.etree import ElementTree as ET

import requests

from transbridge.application.nexus.contracts import NexusAccount, NexusError
from transbridge.application.security.diagnostic_logging import diagnostic_credentials
from transbridge.application.tasks import TaskCancelled

from .client import NexusClient

SINGLE_PART_LIMIT = 100 * 1024 * 1024
_BLOCK = 1024 * 1024
_POLL_ATTEMPTS = 30
_S3_HOST = re.compile(r"(?:[a-z0-9.-]+\.)?s3(?:[.-][a-z0-9-]+)?\.amazonaws\.com")
StorageRequest = Callable[..., AbstractContextManager[requests.Response]]
Progress = Callable[[str, int, int], None]


def _storage_url(value: object) -> str:
    if isinstance(value, str) and value.isascii() and "\\" not in value and value.isprintable():
        try:
            url = urlsplit(value)
            host = url.hostname or ""
            if (
                url.scheme == "https"
                and url.username is None
                and url.port in (None, 443)
                and url.query
                and not url.fragment
                and (_S3_HOST.fullmatch(host) or host == "uploads.nexusmods.com")
            ):
                return value
        except ValueError:
            # URL parser errors may include the signed link.
            raise NexusError("上传链接无效，已停止上传。请查看发布记录。") from None
    raise NexusError("无法确认上传地址是否安全，已停止上传。请查看发布记录。")


def validate_upload_id(value: object) -> str:
    if isinstance(value, str):
        try:
            if str(UUID(value)) == value.lower():
                return value
        except ValueError:
            raise NexusError("无法识别这次上传，请查看发布记录。") from None
    raise NexusError("缺少上传信息，请查看发布记录。")


def _session(response: dict, account_id: int, expected: str | None = None) -> dict:
    data = response.get("data")
    if not isinstance(data, dict):
        raise NexusError("未能获取上传进度，请稍后查看发布记录。")
    user = data.get("user")
    if not isinstance(user, dict) or user.get("id") != str(account_id):
        raise NexusError("这次上传与当前账号不符，请检查登录的账号。")
    upload_id = validate_upload_id(data.get("id"))
    if expected is not None and expected != upload_id:
        raise NexusError("查到的上传信息与本次不符，请查看发布记录。")
    if data.get("state") not in ("created", "available"):
        raise NexusError("无法确认汉化包是否上传成功，请稍后查看发布记录。")
    return data


def _single_part_signature(stream: BinaryIO, filename: str, check: Callable[[], None]) -> tuple[str, dict[str, str]]:
    # Nexus signs the protocol-required MD5 in two encodings.
    digest = hashlib.md5(usedforsecurity=False)
    while chunk := stream.read(_BLOCK):
        check()
        digest.update(chunk)
    stream.seek(0)
    return digest.hexdigest(), {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Content-MD5": b64encode(digest.digest()).decode("ascii"),
    }


@dataclass(slots=True)
class _Part:
    """Known-length requests body. No seek or replay on a connection failure."""

    stream: BinaryIO
    length: int
    total: int
    check: Callable[[], None]
    progress: Progress
    sent: int = 0

    def __len__(self) -> int:
        return self.length

    def __iter__(self) -> Iterator[bytes]:
        while self.sent < self.length:
            self.check()
            chunk = self.stream.read(min(_BLOCK, self.length - self.sent))
            if not chunk:
                raise NexusError("汉化包大小已变化，已停止上传。请重新选择汉化包。")
            yield chunk
            self.sent += len(chunk)
            self.progress("上传汉化包", self.stream.tell(), self.total)


def _complete_response(response: requests.Response) -> None:
    # S3 can report a failed assembly inside an HTTP 200 response.
    body = bytearray()
    for chunk in response.iter_content(8192):
        body.extend(chunk)
        if len(body) > 65536:
            raise NexusError("无法读取上传结果，请稍后查看发布记录。")
    try:
        root = ET.fromstring(body.strip())
    except (ET.ParseError, LookupError, ValueError):
        raise NexusError("无法读取上传结果，请稍后查看发布记录。") from None
    if root.tag.split("}")[-1] != "CompleteMultipartUploadResult":
        raise NexusError("无法确认汉化包是否上传完整，请稍后查看发布记录。")


@contextmanager
def _storage_request(method: str, url: str, **kwargs) -> Iterator[requests.Response]:
    # A fresh session carries no Nexus headers, shared cookies, or .netrc credentials.
    with requests.Session() as session, diagnostic_credentials(url, urlsplit(url).query):
        session.trust_env = False
        with session.request(method, url, **kwargs) as result:
            yield result


class NexusUploads:
    def __init__(self, client: NexusClient, account: NexusAccount, *, storage: StorageRequest | None = None):
        self._client = client
        self._account_id = account.account_id
        self._storage = storage or _storage_request

    def upload_state(self, upload_id: str) -> str:
        response = self._client.request("GET", f"/uploads/{validate_upload_id(upload_id)}")
        return _session(response, self._account_id, upload_id)["state"]

    def upload(
        self,
        path: Path | str,
        *,
        filename: str,
        on_created: Callable[[str], None],
        progress: Progress,
        cancelled: Callable[[], bool],
    ) -> str:
        def check() -> None:
            if cancelled():
                raise TaskCancelled("上传已取消。")
            self._client.ensure_current()

        check()
        if not re.fullmatch(r"[a-zA-Z0-9 _'().-]+\.(?:zip|7z)", filename, re.IGNORECASE | re.ASCII):
            raise NexusError("请选择 ZIP 或 7z 汉化包，并检查发布名称。")
        with Path(path).open("rb") as stream:
            size = os.fstat(stream.fileno()).st_size
            if not size:
                raise NexusError("汉化包是空文件，请重新打包。")
            progress("准备上传", 0, size)
            payload: dict[str, int | str] = {"size_bytes": size, "filename": filename}
            multipart = size > SINGLE_PART_LIMIT
            headers = {}
            if not multipart:
                payload["md5"], headers = _single_part_signature(stream, filename, check)
            check()
            endpoint = "/uploads/multipart" if multipart else "/uploads"
            session = _session(self._client.request("POST", endpoint, json=payload), self._account_id)
            upload_id = session["id"]
            if session["state"] != "created":
                raise NexusError("无法开始上传汉化包，请查看发布记录。")
            on_created(upload_id)
            if multipart:
                self._multipart(session, stream, size, check, progress)
            else:
                part = _Part(stream, size, size, check, progress)
                self._send(_storage_url(session.get("presigned_url")), headers, part)
            if stream.read(1):
                raise NexusError("汉化包大小已变化，已停止上传。请重新选择汉化包。")
        check()
        progress("等待 Nexus Mods 处理汉化包", size, size)
        return self._finalise(upload_id, check)

    def _finalise(self, upload_id: str, check: Callable[[], None]) -> str:
        check()
        _session(self._client.request("POST", f"/uploads/{upload_id}/finalise"), self._account_id, upload_id)
        for attempt in range(_POLL_ATTEMPTS):
            if attempt:
                time.sleep(1)
            try:
                check()
                state = self.upload_state(upload_id)
            except NexusError as exc:
                # The finalise POST was already accepted. A GET failure must
                # never be mistaken for an explicit rejection of that write.
                raise NexusError("汉化包已上传，暂时无法确认处理结果。请稍后查看发布记录。") from exc
            if state == "available":
                return upload_id
        raise NexusError("Nexus Mods 仍在处理汉化包，请稍后查看发布记录。")

    def _multipart(
        self, session: dict, stream: BinaryIO, size: int, check: Callable[[], None], progress: Progress
    ) -> None:
        length = session.get("part_size_bytes")
        urls = session.get("part_presigned_urls")
        if (
            type(length) is not int
            or length <= 0
            or not isinstance(urls, list)
            or len(urls) != (size + length - 1) // length
        ):
            raise NexusError("上传信息与汉化包大小不符，已停止上传。请查看发布记录。")
        complete_url = _storage_url(session.get("complete_presigned_url"))
        parts = [_storage_url(url) for url in urls]
        if len(set(parts)) != len(parts) or complete_url in parts:
            raise NexusError("Nexus Mods 提供了重复的上传地址，已停止上传。请查看发布记录。")
        root = ET.Element("CompleteMultipartUpload")
        for number, url in enumerate(parts, 1):
            chunk = _Part(stream, min(length, size - stream.tell()), size, check, progress)
            etag = self._send(url, {}, chunk)
            if not etag or not etag.strip():
                raise NexusError(f"无法确认第 {number} 部分是否上传成功，已停止上传。请查看发布记录。")
            part = ET.SubElement(root, "Part")
            ET.SubElement(part, "PartNumber").text = str(number)
            ET.SubElement(part, "ETag").text = etag
        check()
        self._send(complete_url, {"Content-Type": "application/xml"}, ET.tostring(root, encoding="utf-8"))

    def _send(self, url: str, headers: dict, body: _Part | bytes) -> str | None:
        if isinstance(body, _Part):
            body.check()
        try:
            with self._storage(
                "PUT" if isinstance(body, _Part) else "POST",
                url,
                headers=headers,
                data=body,
                allow_redirects=False,
                timeout=(10, 90),
                stream=True,
            ) as response:
                status = response.status_code
                if status != 200:
                    raise NexusError("上传未完成，请检查网络并查看发布记录。", status=status)
                if isinstance(body, _Part):
                    if body.sent != body.length:
                        raise NexusError("汉化包未上传完整，请检查网络并查看发布记录。")
                    return response.headers.get("ETag")
                _complete_response(response)
                return None
        except (requests.RequestException, OSError) as exc:
            # Storage exceptions may carry a complete signed URL and request.
            cause = OSError(type(exc).__name__)
        raise NexusError("上传中断，请检查网络并查看发布记录。") from cause
