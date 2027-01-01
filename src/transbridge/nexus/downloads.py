# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exchange a game-scoped file version number for one ephemeral CDN transfer."""

from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
import re
from urllib.parse import urlsplit

import requests

from transbridge.application.nexus.contracts import GAME_DOMAIN, FileVersion, NexusError
from transbridge.application.nexus.downloads import WebDownloadRequired, download_id, save_download
from transbridge.application.security.diagnostic_logging import diagnostic_credentials

from .client import NexusClient

_CDN = re.compile(r"(?:[a-z0-9-]+\.)+nexus-cdn\.com|cf-files\.nexusmods\.com", re.ASCII | re.I)
_WEB_HELP = "无法直接下载原版。请到官网查看权限和可用版本，下载后选择本地文件。"


def _is_cdn_url(url: object) -> bool:
    if not isinstance(url, str) or not url.isascii() or not url.isprintable() or "\\" in url:
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and _CDN.fullmatch(parsed.netloc) is not None
        and bool(parsed.path.strip("/"))
        and not parsed.fragment
    )


def _signed_link(client: NexusClient, identifier: str) -> str:
    try:
        payload = client.request("GET", f"/games/{GAME_DOMAIN}/mod-file-versions/{identifier}/download-link")
    except NexusError as exc:
        if exc.status in {400, 403, 410, 451}:
            raise WebDownloadRequired(_WEB_HELP, status=exc.status) from exc
        raise
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("links"), list):
        raise NexusError("没能获取原版下载链接，请到官网下载。")
    try:
        expires = datetime.fromisoformat(data.get("expires_at"))
    except (TypeError, ValueError):
        expires = None
    if expires is None or expires.tzinfo is None or expires <= datetime.now(UTC):
        raise WebDownloadRequired("下载链接已过期或无效，请到官网下载原版。")
    for link in data["links"]:
        if isinstance(link, dict) and _is_cdn_url(link.get("url")):
            return link["url"]
    raise WebDownloadRequired("无法确认下载地址是否安全，请到官网下载原版。")


class NexusDownloader:
    def __init__(
        self,
        client: NexusClient,
        *,
        is_current: Callable[[], bool] = lambda: True,
        session_factory: Callable[[], requests.Session] = requests.Session,
    ) -> None:
        self._client = client
        self._is_current = is_current
        self._session_factory = session_factory

    def download(
        self,
        version: FileVersion,
        directory: Path | str,
        *,
        cancelled: Callable[[], bool] = lambda: False,
        progress: Callable[[int, int], None] | None = None,
    ) -> Path:
        def checkpoint() -> None:
            if cancelled():
                raise NexusError("已取消下载原版。")
            self._client.ensure_current()
            if not self._is_current():
                raise NexusError("账号或所选文件已更改，请重新选择原版。")

        def receive(write: Callable[[bytes], None]) -> None:
            checkpoint()
            # Issuing a signed link records a download. Do it once, after local checks.
            url = _signed_link(self._client, download_id(version))
            checkpoint()
            with diagnostic_credentials(url, urlsplit(url).query):
                self._transfer(url, write)

        return save_download(version, directory, receive, checkpoint=checkpoint, progress=progress)

    def _transfer(self, url: str, write: Callable[[bytes], None]) -> None:
        try:
            # Isolate API credentials, cookies and .netrc from the signed storage origin.
            with closing(self._session_factory()) as session:
                session.trust_env = False
                with closing(
                    session.get(
                        url,
                        stream=True,
                        allow_redirects=False,
                        timeout=(5, 30),
                        headers={"Accept-Encoding": "identity"},
                    )
                ) as response:
                    if response.status_code in {401, 403, 410, 451}:
                        raise WebDownloadRequired(_WEB_HELP, status=response.status_code)
                    if response.status_code != 200:
                        raise NexusError("原版未下载完成，请到官网查看文件是否可用。", status=response.status_code)
                    for chunk in response.iter_content(chunk_size=256 * 1024):
                        if chunk:
                            write(chunk)
            return
        except OSError as exc:
            # Even a timeout can echo the entire query. Never pass the wire exception to a task.
            cause = OSError(type(exc).__name__)
        raise NexusError("原版下载中断，请检查网络或到官网下载。") from cause
