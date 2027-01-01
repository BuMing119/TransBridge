# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Nexus v3 team, page and changelog queries scoped to a verified account."""

from dataclasses import replace
import re

from transbridge.application.nexus.catalog import Changelog, TeamMod, TeamPage, browse_page
from transbridge.application.nexus.contracts import (
    GAME_DOMAIN,
    FileVersion,
    ModFile,
    ModId,
    ModPage,
    NexusAccount,
    NexusError,
    PageId,
    Selection,
)
from transbridge.application.nexus.privacy import validate_public_text

from .catalog_fields import identifier, object_field, rows, text_field
from .client import NexusClient, check_page
from .files import list_files, list_versions

# Nexus v3 ModSummaryGame identifies Skyrim Special Edition by this ID and domain.
_GAME_ID = "1704"


def _read_team_mod(row: dict) -> TeamMod:
    mod = object_field(row, "mod")
    game = object_field(mod, "game")
    if game.get("id") != _GAME_ID or game.get("domain_name") != GAME_DOMAIN:
        raise NexusError("列表中混有其他游戏的 Mod，请刷新后重试。")
    page_id = text_field(mod, "game_scoped_id")
    affiliation = text_field(row, "affiliation")
    if not re.fullmatch(r"[1-9][0-9]{0,9}", page_id) or affiliation not in {"owner", "contributor"}:
        raise NexusError("无法确认你是否能管理这个 Mod，请到官网查看。")
    page = ModPage(PageId(int(page_id)), ModId(identifier(mod.get("id"))), text_field(mod, "name"))
    return TeamMod(page, affiliation)


def _read_changelog(item: dict) -> Changelog:
    entries = item.get("entries")
    if not isinstance(entries, list) or not all(isinstance(line, str) for line in entries):
        raise NexusError("无法读取更新日志，请到官网查看。")
    for line in entries:
        validate_public_text(line)
    return Changelog(text_field(item, "version"), tuple(entries))


class NexusCatalog:
    def __init__(self, client: NexusClient, account: NexusAccount) -> None:
        self._client = client
        self.account = account

    def team(self, page: int = 1, *, page_size: int = 20) -> TeamPage:
        return self._team_page(page, page_size)

    def _team_page(
        self, page: int, page_size: int, *, owners: bool = False, previous_total: int | None = None
    ) -> TeamPage:
        if type(page) is not int or page < 1 or type(page_size) is not int or not 1 <= page_size <= 100:
            raise NexusError("页码从 1 开始，每页可显示 1 至 100 个 Mod。")
        params = {"game_id": _GAME_ID, "page": page, "page_size": page_size}
        if owners:
            params["affiliation"] = "owner"
        payload = self._client.request("GET", "/team-mods", params=params)
        mods = rows(object_field(payload, "data"), "mods")
        total = check_page(payload, page=page, page_size=page_size, received=len(mods), previous_total=previous_total)
        items = tuple(_read_team_mod(mod) for mod in mods)
        page_ids = {item.page.page_id for item in items}
        mod_ids = {item.page.mod_id for item in items}
        if len(page_ids) != len(items) or len(mod_ids) != len(items):
            raise NexusError("同一个 Mod 在列表中出现多次，请刷新后重试。")
        return TeamPage(items, page, page_size, total)

    def _owns_page(self, page_id: int, mod_id: str) -> bool:
        # A contributor entry alone is insufficient evidence of upload permission.
        page = self._team_page(1, 100, owners=True)
        while True:
            for item in page.items:
                if item.page.mod_id == mod_id:
                    return item.page.page_id == page_id and item.affiliation == "owner"
            if not page.has_next:
                return False
            page = self._team_page(page.page + 1, 100, owners=True, previous_total=page.total_count)

    def lookup(self, page_id: int, *, verify_owner: bool = True) -> ModPage:
        if type(page_id) is not int or not 0 < page_id < 10**10:
            raise NexusError("无法识别这个 Mod，请从官网复制完整的页面链接。")
        response = self._client.request("GET", f"/games/{GAME_DOMAIN}/mods/{page_id}")
        data = object_field(response, "data")
        if data.get("game_id") != _GAME_ID or data.get("game_scoped_id") != str(page_id):
            raise NexusError("游戏或 Mod 与所选页面不符，请检查链接。")
        status = text_field(data, "status")
        if status not in {"published", "not_published", "hidden", "under_moderation"}:
            raise NexusError("这个 Mod 可能已下架，请到官网查看。")
        mod_id = ModId(identifier(data.get("id")))
        uploader = data.get("uploader")
        can_publish = (
            verify_owner
            and status == "published"
            and isinstance(uploader, dict)
            and uploader.get("id") == str(self.account.account_id)
            and self._owns_page(page_id, mod_id)
        )
        return ModPage(
            page_id=PageId(page_id),
            mod_id=mod_id,
            name=text_field(data, "name"),
            author=text_field(data, "author"),
            version=text_field(data, "version"),
            description=None if data.get("description") is None else text_field(data, "description"),
            can_publish=can_publish,
        )

    def files(self, mod_id: str) -> tuple[ModFile, ...]:
        return list_files(self._client, mod_id)

    def versions(self, file_id: str) -> tuple[FileVersion, ...]:
        return list_versions(self._client, file_id)

    def _read_summary(self, mod_id: str) -> str:
        # v3 GetModDetails omits summary. This batch endpoint is a read despite its HTTP verb.
        payload = self._client.request("POST", "/mods/batch", json={"mod_ids": [mod_id]})
        mods = rows(object_field(payload, "data"), "mods")
        if (
            len(mods) != 1
            or mods[0].get("id") != mod_id
            or mods[0].get("game_id") != _GAME_ID
            or mods[0].get("status") != "published"
        ):
            raise NexusError("无法确认当前页面的简介，请刷新后重试。")
        return text_field(mods[0], "summary")

    def refresh(self, selection: Selection) -> Selection:
        """Verify membership again, preserving the selected version by ID rather than list position."""
        target = selection.page
        if target.game_domain != GAME_DOMAIN:
            raise NexusError("请选择《天际特别版》的页面。")
        page, files = browse_page(self, target.page_id, expected_mod_id=identifier(target.mod_id))
        if page.can_publish:
            page = replace(page, summary=self._read_summary(page.mod_id))
        if selection.file is None:
            if selection.version is not None or selection.versions:
                raise NexusError("请先选择文件，再选择版本。")
            return Selection(page, files=files)
        file = next((item for item in files if item.file_id == selection.file.file_id), None)
        if file is None or selection.file.mod_id != page.mod_id:
            raise NexusError("这个页面找不到所选文件，请重新选择。")
        versions = self.versions(file.file_id)
        selected = selection.version
        if selected is not None:
            current = next((item for item in versions if item.version_id == selected.version_id), None)
            if current is None or current.file_id != selected.file_id:
                raise NexusError("所选文件已没有这个版本，请重新选择。")
            selected = current
        return Selection(page, file, versions, selected, files=files)

    def changelogs(self, mod_id: str) -> tuple[Changelog, ...]:
        """Return all page logs or fail explicitly. A truncated history cannot prove an append."""
        path = f"/mods/{identifier(mod_id)}/changelogs"
        logs: list[Changelog] = []
        total = None
        page = 1
        while total is None or len(logs) < total:
            try:
                payload = self._client.request("GET", path, params={"page": page, "page_size": 100})
                items = rows(payload, "data")
                total = check_page(payload, page=page, page_size=100, received=len(items), previous_total=total)
                logs.extend(_read_changelog(item) for item in items)
            except NexusError as exc:
                raise NexusError(
                    f"第 {page} 页更新日志读取失败。{exc}", status=exc.status, retry_after=exc.retry_after
                ) from exc
            page += 1
        return tuple(logs)
