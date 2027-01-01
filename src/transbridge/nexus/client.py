# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Authenticated JSON requests to Nexus only. Storage and CDN transfers use separate transports."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import ceil
import re
import time
from typing import Any, Protocol

import requests

from transbridge.application.nexus.contracts import NexusAccount, NexusError
from transbridge.application.nexus.privacy import safe_detail
from transbridge.application.security.diagnostic_logging import credential_diagnostics

from .auth import api_headers, echoes_api_key, validated_account

_ORIGIN = "https://api.nexusmods.com"
_PATH = re.compile(r"(?:/[A-Za-z0-9_-]+)+")
_TRANSIENT = {429, 500, 502, 503, 504}
_STATUS_MESSAGES = {
    400: "Nexus Mods 未接受填写的内容，请检查后重试。",
    401: "密钥无效或已过期，请用新密钥连接账号。",
    403: "当前账号没有权限，请到 Nexus Mods 官网查看。",
    404: "找不到页面或文件，请到官网检查链接和访问权限。",
    409: "页面或文件已更改，请刷新后重新选择。",
    410: "下载链接已过期，请重新打开官网文件页。",
    422: "Nexus Mods 未接受文件信息，请检查名称和版本。",
    429: "访问过于频繁，请稍后重试。",
    451: "访问受限，请到 Nexus Mods 官网查看访问条件。",
}


class NexusTransport(Protocol):
    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response: ...


def check_page(payload: dict, *, page: int, page_size: int, received: int, previous_total: int | None = None) -> int:
    """Check PaginationMeta against the raw page before applying local game filters."""
    meta = payload.get("meta")
    if (
        not isinstance(meta, dict)
        or type(meta.get("page")) is not int
        or meta["page"] != page
        or page < 1
        or type(meta.get("page_size")) is not int
        or meta["page_size"] != page_size
        or not 1 <= page_size <= 100
        or type(meta.get("total_count")) is not int
        or meta["total_count"] < 0
    ):
        raise NexusError("无法读取这一页，请刷新列表。")
    total = meta["total_count"]
    remaining = total - (page - 1) * page_size
    if (previous_total is not None and total != previous_total) or received != min(page_size, remaining):
        raise NexusError("列表有变化或未加载完整，请刷新列表。")
    return total


def _retry_after(value: str | None) -> int | None:
    if not value:
        return None
    try:
        if value.isascii() and value.isdigit():
            return int(value)
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=UTC)
        return max(0, ceil((date - datetime.now(UTC)).total_seconds()))
    except (ValueError, TypeError, OverflowError):
        # A malformed header must not replace the original HTTP failure.
        return None


def _http_error(response: requests.Response) -> NexusError:
    status = response.status_code
    delay = _retry_after(response.headers.get("Retry-After"))
    message = _STATUS_MESSAGES.get(status, "无法确认结果，请到 Nexus Mods 官网查看。")
    if status == 429 and delay is not None:
        message = f"访问过于频繁，请在 {delay} 秒后重试。"
    return NexusError(message, status=status, retry_after=delay)


def _safe_cause(exc: Exception, api_key: str) -> Exception:
    """Keep useful local causes. Never chain an authenticated URL or wire dump into a traceback."""
    message = str(exc)
    if (
        exc.__cause__ is not None
        or exc.__context__ is not None
        or "?" in message
        or safe_detail(message) != message
        or echoes_api_key(message, api_key)
    ):
        return RuntimeError(f"{type(exc).__name__}（已隐藏请求详情）")
    return exc


class NexusClient:
    """One credential generation. Never follow redirects or replay writes."""

    def __init__(
        self,
        api_key: str,
        *,
        transport: NexusTransport | None = None,
        is_current: Callable[[], bool] | None = None,
        on_unauthorized: Callable[[], None] | None = None,
        wait: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self._transport = requests if transport is None else transport
        self._is_current = is_current
        self._on_unauthorized = on_unauthorized
        self._revoked = False
        self._wait = wait

    def ensure_current(self) -> None:
        """Check immediately before each API call or separate storage transfer."""
        if self._revoked or (self._is_current is not None and not self._is_current()):
            raise NexusError("Nexus Mods 账号已切换或授权已失效，请重新连接账号。", status=401)

    def validate(self) -> NexusAccount:
        # v3 does not expose a current-user endpoint. Use the same identity contract
        # as Nexus-Mods/node-nexus-api's validateKey, never a team mod's author.
        payload = self._send("GET", "/v1/users/validate")
        return validated_account(payload, self._api_key)

    def request(
        self, method: str, path: str, *, params: Mapping[str, Any] | None = None, json: dict | None = None
    ) -> dict:
        method = method.upper()
        if method not in {"GET", "POST", "PATCH"} or not _PATH.fullmatch(path):
            raise NexusError("无法访问这个地址，请从 Nexus Mods 官网打开页面。")
        return self._send(method, "/v3" + path, params=params, json=json)

    @credential_diagnostics
    def _send(self, method: str, path: str, **kwargs: Any) -> dict:
        # The download-link GET also records a download. It is not a pure read.
        retryable = method == "GET" and not path.endswith("/download-link")
        attempts = 3 if retryable else 1
        for attempt in range(attempts):
            self.ensure_current()
            try:
                response = self._transport.request(
                    method,
                    _ORIGIN + path,
                    headers=api_headers(self._api_key),
                    timeout=(5, 30),
                    allow_redirects=False,
                    **kwargs,
                )
            except OSError as exc:
                if attempt + 1 == attempts or isinstance(exc, requests.exceptions.SSLError):
                    message = "连接超时" if isinstance(exc, (requests.Timeout, TimeoutError)) else "连接失败"
                    raise NexusError(
                        f"Nexus Mods {message}，请检查网络。若发布中断，请先查看发布记录。"
                    ) from _safe_cause(exc, self._api_key)
                delay = None
            else:
                try:
                    if method == "GET" or path == "/v3/mods/batch":
                        # Do not let a late read populate a new account. A completed
                        # write must still reach the original release journal.
                        self.ensure_current()
                    if response.status_code == 401:
                        self._revoked = True
                        if self._on_unauthorized is not None:
                            self._on_unauthorized()
                    if response.status_code not in _TRANSIENT or attempt + 1 == attempts:
                        return _decode(response, method, path, self._api_key)
                    delay = _retry_after(response.headers.get("Retry-After"))
                    if delay is not None and delay > 5:
                        raise _http_error(response)
                finally:
                    if response.raw is not None:
                        response.close()
            self._wait(0.25 * 2**attempt if delay is None else delay)
        raise AssertionError("unreachable")


def _decode(response: requests.Response, method: str, path: str, api_key: str) -> dict:
    if method == "PATCH":
        if response.status_code == 204:
            return {}
        raise _http_error(response)
    if response.status_code not in ((200, 201) if method == "POST" else (200,)):
        raise _http_error(response)
    try:
        payload = response.json()
    except ValueError as exc:
        raise NexusError("无法读取 Nexus Mods 的回复，请到官网查看结果。") from _safe_cause(exc, api_key)
    if not isinstance(payload, dict) or (path.startswith("/v3/") and not isinstance(payload.get("data"), (dict, list))):
        raise NexusError("Nexus Mods 提供的信息不完整，请到官网查看结果。")
    if path.startswith("/v3/") and echoes_api_key(payload, api_key):
        raise NexusError("Nexus Mods 的回复含有个人密钥，已停止处理。请到官网更换密钥。")
    return payload
