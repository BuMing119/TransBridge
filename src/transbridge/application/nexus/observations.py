# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One bounded, serial pass over selected Nexus objects, shared by all projects."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from time import time
from typing import Protocol

from .catalog import CatalogPort, browse_page
from .contracts import FileVersion, NexusError
from .privacy import validate_public_text
from .update_check import ChainStatus, compare_chain


@dataclass(frozen=True, slots=True)
class ChainKey:
    account_id: int
    page_id: int
    mod_id: str
    file_id: str


@dataclass(frozen=True, slots=True)
class Observation:
    versions: tuple[FileVersion, ...] = ()
    checked_at: float | None = None
    previous_head: str = ""
    error: str = ""
    page_name: str = ""
    file_name: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.page_name, str) or not isinstance(self.file_name, str):
            raise NexusError("无法读取文件名称，请重新检查。")
        validate_public_text(self.page_name)
        validate_public_text(self.file_name)

    def compare(self, file_id: str, version_id: str = "", version: str = "") -> ChainStatus:
        result = compare_chain(
            file_id, self.versions, version_id=version_id, version=version, previous_head=self.previous_head
        )
        if self.error:
            return ChainStatus("检查失败", result.latest, self.error)
        if self.checked_at is None:
            return ChainStatus("未确认", None, "还没有检查过这个文件。")
        return result


class ObservationCache(Protocol):
    def get(self, key: ChainKey) -> Observation: ...
    def put(self, key: ChainKey, observation: Observation, *, started_at: float) -> None: ...


def _failure(exc: NexusError) -> str:
    if exc.status == 429:
        wait = f"{exc.retry_after} 秒后" if exc.retry_after else "稍后"
        return f"访问 Nexus Mods 过于频繁，请{wait}重试。"
    return {
        401: "账号授权已失效，请重新连接 Nexus Mods。",
        403: "当前账号无法查看这个文件，请到官网检查权限。",
        404: "找不到页面或文件，请到官网确认是否还在。",
    }.get(exc.status, "没能查到文件版本，请检查网络和页面链接后重试。")


class CheckCancelled(Exception):
    """A deliberate stop, preserving completed checks and leaving untouched files alone."""


class Observations:
    """Per-run memoization also shares failures. No network I/O when refresh is off."""

    def __init__(
        self,
        catalog: CatalogPort | None,
        cache: ObservationCache,
        *,
        refresh: bool,
        cancelled: Callable[[], bool],
    ) -> None:
        self._catalog = catalog
        self._cache = cache
        self._refresh = refresh
        self._cancelled = cancelled
        self._pages: dict[tuple[int, str], tuple[str, dict[str, str]] | NexusError] = {}
        self._results: dict[ChainKey, Observation] = {}
        self._blocked = ""
        self.errors: list[str] = []

    def get(self, key: ChainKey) -> Observation:
        if key not in self._results:
            self._results[key] = self._query(key)
        return self._results[key]

    def _query(self, key: ChainKey) -> Observation:
        try:
            previous = self._cache.get(key)
        except NexusError as exc:
            self.errors.append(str(exc))
            previous = Observation()
        if not self._refresh:
            return previous
        if self._blocked or self._catalog is None:
            return replace(previous, error=self._blocked or "请先连接 Nexus Mods。")
        started = time()
        try:
            current = self._read(key, self._catalog)
        except NexusError as exc:
            error = _failure(exc)
            if exc.status in {401, 429}:
                self._blocked = error
            result = replace(previous, error=error)
        else:
            prior = compare_chain(key.file_id, previous.versions, previous_head=previous.previous_head)
            head = previous.previous_head if prior.status == "待核实" else ""
            if not head and prior.latest:
                head = prior.latest.version_id
            result = replace(current, previous_head=head)
        try:
            self._cache.put(key, result, started_at=started)
        except NexusError as exc:
            self.errors.append(str(exc))
        return result

    def _read(self, key: ChainKey, catalog: CatalogPort) -> Observation:
        page = key.page_id, key.mod_id
        if self._cancelled():
            raise CheckCancelled
        if page not in self._pages:
            try:
                mod, files = browse_page(catalog, key.page_id, expected_mod_id=key.mod_id, verify_owner=False)
                self._pages[page] = mod.name, {item.file_id: item.name for item in files}
            except NexusError as exc:
                self._pages[page] = exc
        details = self._pages[page]
        if isinstance(details, NexusError):
            raise details
        page_name, names = details
        if key.file_id not in names:
            raise NexusError("页面上找不到这个文件。", status=404)
        if self._cancelled():
            raise CheckCancelled
        versions = catalog.versions(key.file_id)
        for item in versions:
            validate_public_text(item.version)
            validate_public_text(item.name)
        return Observation(versions, time(), page_name=page_name, file_name=names[key.file_id])
