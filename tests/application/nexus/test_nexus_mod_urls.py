"""A pasted web link contributes only a validated SSE page number."""

import pytest

from transbridge.application.nexus.catalog import parse_mod_url
from transbridge.application.nexus.contracts import NexusError


@pytest.mark.parametrize(
    "url",
    [
        "https://www.nexusmods.com/skyrimspecialedition/mods/3200?tab=files&file_id=9924#file",
        " HTTPS://NEXUSMODS.COM/skyrimspecialedition/mods/3200/ ",
    ],
)
def test_pasted_url_discards_query_and_fragment(url):
    assert parse_mod_url(url) == 3200


@pytest.mark.parametrize(
    "url",
    [
        "",
        "3200",
        "http://nexusmods.com/skyrimspecialedition/mods/1",
        "https://www.nexusmods.com.example.com/skyrimspecialedition/mods/1",
        "https://example.com@www.nexusmods.com/skyrimspecialedition/mods/1",
        "https://www.nexusmods.com@example.com/skyrimspecialedition/mods/1",
        "https://www.nexusmods.com:80/skyrimspecialedition/mods/1",
        "https://www.nexusmods.com/skyrim/mods/1",
        "https://www.nexusmods.com/skyrimspecialedition/mods/0",
        "https://www.nexusmods.com/skyrimspecialedition/mods/1/../../2",
        "https://www.nexusmods.com/skyrimspecialedition/mods/1%2F2",
        "https://www.nexusmods.com/skyrimspecialedition/mods/１",
        "https://www.nexusmods.com/skyrimspecialedition/mods/1\n2",
        "https://[broken/mods/1?key=canary",
    ],
)
def test_rejected_link_cannot_be_forwarded_or_echoed(url):
    with pytest.raises(NexusError) as error:
        parse_mod_url(url)
    assert "canary" not in str(error.value)
