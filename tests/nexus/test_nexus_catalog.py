"""Synthetic v3 catalog and changelog fixtures. Never contact an external service."""

from dataclasses import replace
import io
import json

import pytest
import requests

from transbridge.application.nexus.catalog import Changelog, browse_page
from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError, Selection
from transbridge.nexus.client import NexusClient
from transbridge.nexus.mods import NexusCatalog

GAME = {"id": "1704", "domain_name": "skyrimspecialedition"}
MOD = {"id": "79001", "game_scoped_id": "51", "name": "汉化", "game": GAME}
TEAM = {"affiliation": "owner", "mod": MOD}
PAGE = {
    "data": {
        "game_id": GAME["id"],
        "id": MOD["id"],
        "game_scoped_id": "51",
        "name": "汉化",
        "author": "翻译组",
        "uploader": {"id": "19", "name": "译者"},
        "description": "[b]原文[/b]",
        "version": "1.2",
        "status": "published",
    }
}
SUMMARY = {"data": {"mods": [{"id": MOD["id"], "game_id": GAME["id"], "summary": "简介", "status": "published"}]}}
FILES = {"data": {"mod_files": [{"id": "22", "name": "Main"}, {"id": "44", "name": "Main"}]}}
VERSION = {
    "id": "130",
    "game_scoped_id": "706",
    "file": {"id": "22", "name": "Main"},
    "version": "1.1",
    "category": "main",
    "name": "Main",
    "uploaded_at": "2026-01-03T00:00:00Z",
    "position": "9.50",
    "size_in_bytes": 110,
}
CHOICE = Selection(ModPage(51, "79001", "汉化"), ModFile("79001", "22", "Old name"))


def paged(data, total, page=1, size=100):
    return {"data": data, "meta": {"page": page, "page_size": size, "total_count": total}}


class FixtureTransport:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        base = "https://api.nexusmods.com/v3"
        assert url.startswith(base)
        self.calls.append((method, url.removeprefix(base), kwargs.get("params"), kwargs.get("json")))
        payload = next(self.responses)
        response = requests.Response()
        response.status_code = payload if isinstance(payload, int) else 200
        response.raw = io.BytesIO(json.dumps(payload).encode())
        return response


def catalog(transport):
    return NexusCatalog(NexusClient("synthetic-key", transport=transport), NexusAccount(19, "译者"))


def test_team_directory_is_game_scoped_paginated_and_not_permission_evidence():
    contributor = {"affiliation": "contributor", "mod": dict(MOD, id="79002", game_scoped_id="52")}
    transport = FixtureTransport(
        paged({"mods": [TEAM]}, 2, size=1),
        paged({"mods": [contributor]}, 2, page=2, size=1),
        paged({"mods": []}, 0, size=20),
    )
    service = catalog(transport)
    first = service.team(page_size=1)
    second = service.team(2, page_size=1)
    assert first.has_next and not second.has_next
    assert service.team().items == ()
    assert first.items[0].page.name == second.items[0].page.name
    assert [item.page.page_id for item in first.items + second.items] == [51, 52]
    assert second.items[0].affiliation == "contributor"
    assert not first.items[0].page.can_publish
    assert transport.calls[1] == ("GET", "/team-mods", {"game_id": "1704", "page": 2, "page_size": 1}, None)


def test_original_can_be_read_without_ownership_and_without_browsing_the_account():
    transport = FixtureTransport({"data": dict(PAGE["data"], uploader={"id": "20", "name": "译者"})}, FILES)
    page, files = browse_page(catalog(transport), 51, expected_mod_id="79001")
    assert page.author == "翻译组" and not page.can_publish
    assert [file.file_id for file in files] == ["22", "44"]
    assert [call[:2] for call in transport.calls] == [
        ("GET", "/games/skyrimspecialedition/mods/51"),
        ("GET", "/mods/79001/files"),
    ]


def test_update_checks_do_not_load_the_owner_directory_or_grant_upload_permission():
    transport = FixtureTransport(PAGE, FILES)
    page, files = browse_page(catalog(transport), 51, expected_mod_id="79001", verify_owner=False)
    assert files and not page.can_publish
    assert all(call[1] != "/team-mods" for call in transport.calls)


def test_owner_is_revalidated_and_a_demotion_does_not_modify_the_previous_choice():
    transport = FixtureTransport(
        PAGE,
        paged({"mods": [TEAM]}, 1),
        PAGE,
        paged({"mods": [dict(TEAM, affiliation="contributor")]}, 1),
        FILES,
        {"data": {"versions": []}},
    )
    service = catalog(transport)
    target = replace(CHOICE, page=service.lookup(51))
    current = service.refresh(target)
    assert target.page.can_publish and not current.page.can_publish
    assert all(call[0] == "GET" for call in transport.calls)
    assert transport.calls[1][2]["affiliation"] == "owner"


def test_adding_a_file_retains_the_remote_inventory_after_a_late_owner_match():
    others = [dict(TEAM, mod=dict(MOD, id=str(80000 + n), game_scoped_id=str(100 + n))) for n in range(100)]
    transport = FixtureTransport(
        PAGE,
        paged({"mods": others}, 101),
        paged({"mods": [TEAM]}, 101, page=2),
        FILES,
        SUMMARY,
    )
    current = catalog(transport).refresh(Selection(CHOICE.page))
    assert current.page.can_publish and current.file is None
    assert [item.file_id for item in current.files] == ["22", "44"]
    assert transport.calls[2][2]["page"] == 2


def test_another_games_team_entry_is_rejected_even_with_a_matching_url_number():
    other = dict(TEAM, mod=dict(MOD, game={"id": "1704", "domain_name": "fallout4"}))
    with pytest.raises(NexusError, match="游戏"):
        catalog(FixtureTransport(paged({"mods": [other]}, 1, size=20))).team()


def test_summary_from_another_page_is_never_used_for_the_diff():
    wrong = {"data": {"mods": [dict(SUMMARY["data"]["mods"][0], id="99999")]}}
    with pytest.raises(NexusError, match="简介"):
        catalog(FixtureTransport(PAGE, paged({"mods": [TEAM]}, 1), FILES, wrong)).refresh(CHOICE)


def test_refresh_validates_chain_and_preserves_selected_version_without_guessing_from_order():
    later = dict(VERSION, id="131", version="1.2", game_scoped_id="707", position="11.00")
    transport = FixtureTransport(
        PAGE,
        paged({"mods": [TEAM]}, 1),
        FILES,
        SUMMARY,
        {"data": {"versions": [later, VERSION]}},
    )
    choice = replace(CHOICE, version=FileVersion("22", "130", "1.1"))
    current = catalog(transport).refresh(choice)
    assert current.page.summary == "简介" and current.page.description == "[b]原文[/b]"
    assert current.file.name == "Main" and len(current.files) == 2
    assert current.version == current.versions[1]
    assert current.version.game_scoped_id == "706" and current.version.position == "9.50"
    assert transport.calls[-1][:2] == ("GET", "/mod-files/22/versions")
    assert [call for call in transport.calls if call[0] != "GET"] == [
        ("POST", "/mods/batch", None, {"mod_ids": ["79001"]})
    ]


@pytest.mark.parametrize(
    "changed",
    [{"game_id": "999"}, {"game_scoped_id": "52"}, {"id": "79005"}, {"status": "removed"}],
)
def test_unexpected_page_never_redirects_file_selection(changed):
    payload = {"data": PAGE["data"] | changed | {"uploader": None}}
    with pytest.raises(NexusError):
        catalog(FixtureTransport(payload)).refresh(CHOICE)


@pytest.mark.parametrize(
    "versions",
    [
        [],
        [dict(VERSION, file={"id": "44"})],
        [dict(VERSION, size_in_bytes=True)],
        [dict(VERSION, game_scoped_id="bad-id")],
        [VERSION, VERSION],
        [dict(VERSION, id="140")],
    ],
)
def test_removed_cross_chain_or_malformed_version_blocks_refresh(versions):
    original = {"data": dict(PAGE["data"], uploader=None)}
    service = catalog(FixtureTransport(original, FILES, {"data": {"versions": versions}}))
    with pytest.raises(NexusError):
        service.refresh(replace(CHOICE, version=FileVersion("22", "130", "1.1")))


def test_invalid_path_segments_never_reach_the_transport():
    service = catalog(FixtureTransport())
    with pytest.raises(NexusError):
        service.versions("123/other")
    with pytest.raises(NexusError):
        service.files("../elsewhere")


def test_missing_version_fields_offer_a_next_step_without_showing_api_field_names():
    incomplete = {key: value for key, value in VERSION.items() if key != "game_scoped_id"}
    service = catalog(FixtureTransport({"data": {"versions": [incomplete]}}))
    with pytest.raises(NexusError, match="刷新|官网") as raised:
        service.versions("22")
    assert "game_scoped_id" not in str(raised.value)


def test_catalog_excludes_signed_urls_but_retains_public_links_in_logs():
    signed = "https://cdn.invalid/file?key=canary&expires=17303"
    public = "https://www.nexusmods.com/skyrimspecialedition/mods/51?tab=files"
    transport = FixtureTransport(
        {"data": dict(PAGE["data"], uploader=None, description=signed)},
        {"data": {"mod_files": [{"id": "1", "name": signed}]}},
        {"data": {"versions": [dict(VERSION, version=signed)]}},
        paged([{"version": "1", "entries": [signed]}], 1),
        paged([{"version": "1", "entries": [public]}], 1),
    )
    service = catalog(transport)
    for read, key in (
        (service.lookup, 51),
        (service.files, "79001"),
        (service.versions, "22"),
        (service.changelogs, "1"),
    ):
        with pytest.raises(NexusError) as error:
            read(key)
        assert "canary" not in str(error.value)
    assert service.changelogs("1") == (Changelog("1", (public,)),)


def test_changelogs_read_every_page_and_preserve_missing_or_repeated_labels():
    first = [{"version": f"v{i}", "entries": ["首发"]} for i in range(100)]
    transport = FixtureTransport(
        paged(first, 101),
        paged([{"version": "v1", "entries": ["补充"]}], 101, page=2),
        paged([], 0),
    )
    service = catalog(transport)
    result = service.changelogs("79001")
    assert len(result) == 101
    assert result[1] == Changelog("v1", ("首发",)) and result[-1] == Changelog("v1", ("补充",))
    assert transport.calls[-1] == ("GET", "/mods/79001/changelogs", {"page": 2, "page_size": 100}, None)
    assert service.changelogs("79001") == ()


@pytest.mark.parametrize("response", [403, paged([], 100, page=2)])
def test_incomplete_changelog_is_not_evidence(response):
    first = [{"version": f"v{i}", "entries": ["发布"]} for i in range(100)]
    with pytest.raises(NexusError, match="第 2 页") as error:
        catalog(FixtureTransport(paged(first, 101), response)).changelogs("79001")
    assert isinstance(error.value.__cause__, NexusError)
    if response == 403:
        assert error.value.status == 403
