# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read-only browsing. A selection is local to the caller until explicitly saved."""

from dataclasses import dataclass
import re
from typing import Protocol
from urllib.parse import urlsplit

from .contracts import GAME_DOMAIN, FileVersion, ModFile, ModPage, NexusError, PageId, Selection


@dataclass(frozen=True, slots=True)
class TeamMod:
    page: ModPage
    affiliation: str


@dataclass(frozen=True, slots=True)
class TeamPage:
    items: tuple[TeamMod, ...]
    page: int
    page_size: int
    total_count: int

    @property
    def has_next(self) -> bool:
        return self.page * self.page_size < self.total_count


@dataclass(frozen=True, slots=True)
class Changelog:
    """Entries for one *page* version. A label can occur more than once."""

    version: str
    entries: tuple[str, ...]


class CatalogPort(Protocol):
    def team(self, page: int = 1, *, page_size: int = 20) -> TeamPage: ...

    def lookup(self, page_id: int, *, verify_owner: bool = True) -> ModPage: ...

    def files(self, mod_id: str) -> tuple[ModFile, ...]: ...

    def versions(self, file_id: str) -> tuple[FileVersion, ...]: ...

    def changelogs(self, mod_id: str) -> tuple[Changelog, ...]: ...

    def refresh(self, selection: Selection) -> Selection: ...


def parse_mod_url(url: str) -> PageId:
    """Extract the page number only. Never pass a pasted URL or query to the network."""
    url = url.strip()
    if not url or any(ord(char) < 32 for char in url):
        raise NexusError("请粘贴 Nexus Mods 的完整页面链接。")
    try:
        parts = urlsplit(url.partition("?")[0].partition("#")[0])
    except ValueError:
        raise NexusError("链接格式有误，请重新复制官网页面链接。") from None
    if parts.scheme != "https" or parts.netloc.lower() not in {"www.nexusmods.com", "nexusmods.com"}:
        raise NexusError("只接受 Nexus Mods 官网的 HTTPS 页面链接。")
    match = re.fullmatch(rf"/{GAME_DOMAIN}/mods/([1-9][0-9]{{0,9}})/?", parts.path)
    if match is None:
        raise NexusError("请使用《天际特别版》的 Mod 页面链接。")
    return PageId(int(match[1]))


def browse_page(
    catalog: CatalogPort, page_id: int, *, expected_mod_id: str | None = None, verify_owner: bool = True
) -> tuple[ModPage, tuple[ModFile, ...]]:
    page = catalog.lookup(page_id, verify_owner=verify_owner)
    if page.game_domain != GAME_DOMAIN or page.page_id != page_id:
        raise NexusError("返回的游戏或页面编号不匹配，请重新选择。")
    if expected_mod_id is not None and expected_mod_id != page.mod_id:
        raise NexusError("页面身份已改变，请刷新目录并重新选择。")
    files = catalog.files(page.mod_id)
    if any(file.mod_id != page.mod_id for file in files):
        raise NexusError("文件与页面不匹配，请刷新目录。")
    return page, files
