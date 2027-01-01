from dataclasses import replace
import sqlite3

import pytest

from transbridge.application.nexus.contracts import FileVersion, NexusError
from transbridge.application.nexus.observations import ChainKey, Observation
from transbridge.persistence.nexus.check_cache import CheckCache

KEY = ChainKey(1, 2, "mod", "main")
HEAD = FileVersion("main", "id1", "v1", "1")


def test_observation_cache_rejects_late_replies_and_separates_accounts(tmp_path):
    cache = CheckCache(tmp_path / "cache.sqlite3")
    assert cache.get(KEY) == Observation() and not cache.path.exists()
    latest = Observation((HEAD,), 100)
    cache.put(KEY, latest, started_at=90.0)
    other = replace(KEY, account_id=2)
    cache.put(other, latest, started_at=91.0)
    cache.put(KEY, Observation(error="断开"), started_at=80.0)
    assert cache.get(KEY) == latest
    cache.clear(account_id=1)
    assert cache.get(KEY) == Observation() and cache.get(other) == latest
    cache.clear()
    assert cache.get(other) == Observation()


@pytest.mark.parametrize(
    "value", ["key=private&expires=17303", "X-Amz-Signature=private", "https://example.invalid/path", "api_key=private"]
)
def test_cache_refuses_signed_metadata_even_without_url(tmp_path, value):
    cache = CheckCache(tmp_path / "cache.sqlite3")
    for data in (Observation(error=value), Observation((replace(HEAD, name=value),), 100)):
        with pytest.raises(NexusError):
            cache.put(KEY, data, started_at=80.0)
        assert not cache.path.exists()


def test_tampered_cache_cannot_surface_private_or_invalid_values(tmp_path):
    cache = CheckCache(tmp_path / "cache.sqlite3")
    cache.put(KEY, Observation((HEAD,), 100), started_at=80.0)
    db = sqlite3.connect(cache.path)
    try:
        for field in ('"error":"key=private"', '"checked_at":"bad"', '"checked_at":1e301'):
            with db:
                db.execute("UPDATE file_observations SET payload=?", ('{"versions":[],' + field + "}",))
            with pytest.raises(NexusError) as error:
                cache.get(KEY)
            assert "private" not in str(error.value)
    finally:
        db.close()
