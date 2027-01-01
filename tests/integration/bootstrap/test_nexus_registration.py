"""Verify distribution gating on the same composition path as the desktop."""

from contextlib import closing
import sys

import pytest

from tests.contracts.config.test_unified_repository import MemoryStore
from tests.nexus.test_client import KEY, Transport, response
from transbridge.application.nexus.contracts import NexusError
from transbridge.bootstrap import build_runtime
from transbridge.config.nexus import NexusPreferences


@pytest.mark.parametrize("frozen", (True, False))
def test_source_and_explicit_test_builds_can_verify_but_ordinary_installations_are_offline(
    tmp_path, monkeypatch, frozen
):
    settings = {"ui_config_path": tmp_path / "settings.ini", "persistence_v2_root": tmp_path / "storage"}
    store = MemoryStore()
    transport = Transport(response({"user_id": 41, "name": "译者"}), response({"user_id": 42, "name": "候选"}))
    monkeypatch.setattr("transbridge.config.repository.default_credential_store", lambda: store)
    monkeypatch.setattr("transbridge.nexus.client.requests.request", transport.request)
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    testing = {**settings, "nexus_personal_testing": True} if frozen else settings
    with closing(build_runtime(testing)) as runtime:
        config = runtime.use_cases.resolve("nexus_config")
        assert not config.connection_restriction
        config.apply(config.preferences, generation=0, verified=config.verify(KEY, generation=0))
        candidate = config.verify("candidate-key", generation=1)
        old_client = config.client()

    monkeypatch.setattr(sys, "frozen", True)
    with closing(build_runtime(settings)) as runtime:
        config = runtime.use_cases.resolve("nexus_config")
        assert config.account.account_id == 41 and config.generation == 1
        assert "应用注册" in config.connection_restriction
        with pytest.raises(NexusError, match="应用注册"):
            config.client()
        with pytest.raises(NexusError, match="应用注册"):
            config.verify(KEY, generation=1)
        with pytest.raises(NexusError, match="应用注册"):
            config.apply(config.preferences, generation=1, verified=candidate)
        assert config.authorized_account(1) is None
        prefs = NexusPreferences(output_dir="D:/离线成品", archive_format="7z")
        config.apply(prefs, generation=1)
        assert config.account.account_id == 41 and len(store.values) == 1
        config.apply(prefs, generation=1, disconnect=True)
        assert config.account is None and not store.values
        with pytest.raises(NexusError):
            old_client.validate()

    # A truthy string is not an explicit test-build designation.
    with closing(build_runtime({**settings, "nexus_personal_testing": "True"})) as runtime:
        config = runtime.use_cases.resolve("nexus_config")
        assert config.connection_restriction and config.preferences == prefs
    assert len(transport.calls) == 2
