"""Stable identities for Skyrim Special Edition and the Nexus Mods API.

Game-scoped numbers in web links and opaque service identifiers are distinct.
Neither filenames nor display names identify a mod, a file or a release.
"""

from dataclasses import dataclass
from typing import NewType

GAME_DOMAIN = "skyrimspecialedition"
AccountId = NewType("AccountId", int)
PageId = NewType("PageId", int)
ModId = NewType("ModId", str)
FileId = NewType("FileId", str)
VersionId = NewType("VersionId", str)
DownloadId = NewType("DownloadId", str)


class NexusError(Exception):
    """A user-safe explanation. Never include a response body or an authenticated URL."""

    def __init__(self, message: str, *, status: int | None = None, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


@dataclass(frozen=True, slots=True)
class NexusAccount:
    account_id: AccountId
    name: str


@dataclass(frozen=True, slots=True)
class ModPage:
    page_id: PageId
    mod_id: ModId
    name: str
    author: str = ""
    version: str = ""
    description: str | None = None
    summary: str | None = None
    can_publish: bool = False
    game_domain: str = GAME_DOMAIN

    @property
    def url(self) -> str:
        return f"https://www.nexusmods.com/{self.game_domain}/mods/{self.page_id}"


@dataclass(frozen=True, slots=True)
class ModFile:
    mod_id: ModId
    file_id: FileId
    name: str


@dataclass(frozen=True, slots=True)
class FileVersion:
    file_id: FileId
    version_id: VersionId
    version: str
    position: str = ""
    game_scoped_id: DownloadId | None = None
    name: str = ""
    category: str = ""
    uploaded_at: str = ""
    size_in_bytes: int | None = None


@dataclass(frozen=True, slots=True)
class Selection:
    """Explicit browsing choice. No permission or project mutation is implied."""

    page: ModPage
    file: ModFile | None = None
    versions: tuple[FileVersion, ...] = ()
    version: FileVersion | None = None
    files: tuple[ModFile, ...] = ()
