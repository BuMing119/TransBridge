"""Verify independent Nexus credentials and revocation without contacting the service."""

from functools import partial

import pytest

from tests.contracts.config.test_unified_repository import MemoryStore
from tests.nexus.test_client import KEY, Transport, response
from transbridge.application.nexus.contracts import NexusAccount, NexusError
from transbridge.bootstrap.nexus import build_nexus_client
from transbridge.config.nexus import NexusConfig, NexusPreferences
from transbridge.config.paratranz_credentials import CredentialRef, SecretValue, UnavailableCredentialStore
from transbridge.config.repository import ConfigRepository


def _account(number):
    return response({"user_id": number, "name": f"译者 {number}"})


def _config(repository, transport):
    return NexusConfig(repository, client_factory=partial(build_nexus_client, transport=transport))


def test_nexus_validation_and_restart_never_reuse_the_paratranz_credential(tmp_path):
    store = MemoryStore()
    store.set(CredentialRef(), SecretValue("other-service"))
    repository = ConfigRepository(tmp_path / "settings.ini", legacy_path=tmp_path / "legacy", credential_store=store)
    repository.update_sections({"paratranz": {"credential_ref": CredentialRef().target_name, "user_id": 41}})
    transport = Transport(_account(7), _account(8))
    config = _config(repository, transport)
    changes = []
    unsubscribe = config.subscribe(lambda: changes.append(config.account))
    assert not transport.calls and not config.account and not config.authorized_account(0)
    receipt = config.verify(KEY, generation=0)
    assert config.account is None and KEY not in repr(receipt)
    assert len(store.values) == 1
    prefs = NexusPreferences("D:/下载", "D:/成品", "7z", True, False)
    config.apply(prefs, verified=receipt, generation=0)
    assert KEY not in repository.path.read_text(encoding="utf-8")
    assert changes == [NexusAccount(7, "译者 7")]
    assert config.authorized_account(1) == config.account
    assert len(store.values) == 2
    assert repository.load().value("nexus", "credential_ref").startswith("TransBridge.NexusMods:")
    restarted = _config(repository, transport)
    assert restarted.preferences == prefs and restarted.account == config.account
    assert len(transport.calls) == 1
    old = config.client()
    replacement = restarted.verify("different-key", generation=1)
    restarted.apply(prefs, verified=replacement, generation=1)
    assert len(store.values) == 2 and restarted.generation == 2
    with pytest.raises(NexusError):
        old.request("GET", "/team-mods")
    with pytest.raises(NexusError):
        restarted.apply(prefs, verified=receipt, generation=2)
    assert config.authorized_account(1) is None
    config.refresh()
    assert config.account == NexusAccount(8, "译者 8")
    assert changes == [NexusAccount(7, "译者 7"), NexusAccount(8, "译者 8")]
    config.apply(NexusPreferences(), generation=2)
    assert len(changes) == 2
    restarted.refresh()
    client = restarted.client()
    restarted.apply(prefs, disconnect=True, generation=2)
    with pytest.raises(NexusError):
        client.validate()
    assert len(transport.calls) == 2 and not restarted.account
    assert list(store.values) == [CredentialRef().target_name]
    assert repository.load().value("paratranz", "user_id") == "41"
    assert _config(repository, transport).preferences == prefs
    unsubscribe()


def test_unauthorized_client_invalidates_current_peers_but_not_a_replacement(tmp_path):
    transport = Transport(_account(7), response(status=401), response(status=401), _account(8))
    repository = ConfigRepository(
        tmp_path / "settings.ini", legacy_path=tmp_path / "legacy", credential_store=MemoryStore()
    )
    config = _config(repository, transport)
    config.apply(config.preferences, verified=config.verify(KEY, generation=0), generation=0)
    first, second = config.client(), config.client()
    with pytest.raises(NexusError) as invalid:
        config.verify("invalid", generation=1)
    assert invalid.value.status == 401
    assert config.authorized_account(1) == config.account
    with pytest.raises(NexusError) as revoked:
        first.request("GET", "/team-mods")
    assert revoked.value.status == 401
    assert config.authorized_account(1) is None
    with pytest.raises(NexusError):
        second.validate()
    with pytest.raises(NexusError):
        config.client()
    assert len(transport.calls) == 3
    config.apply(config.preferences, verified=config.verify("replacement", generation=1), generation=1)
    assert config.authorized_account(2) == NexusAccount(8, "译者 8")


def test_offline_preferences_work_without_secure_storage_but_connections_fail_closed(tmp_path):
    repository = ConfigRepository(
        tmp_path / "settings.ini", legacy_path=tmp_path / "legacy", credential_store=UnavailableCredentialStore()
    )
    config = _config(repository, Transport(_account(1)))
    config.apply(NexusPreferences(output_dir="D:/成品"), generation=0)
    before = repository.path.read_bytes()
    with pytest.raises(NexusError, match="凭据管理器"):
        config.apply(config.preferences, verified=config.verify(KEY, generation=0), generation=0)
    assert config.account is None and repository.path.read_bytes() == before


def test_write_failure_removes_staged_credential_and_preserves_old_connection(tmp_path, monkeypatch):
    store = MemoryStore()
    repository = ConfigRepository(tmp_path / "settings.ini", legacy_path=tmp_path / "legacy", credential_store=store)
    transport = Transport(_account(1), _account(2), _account(1))
    config = _config(repository, transport)
    config.apply(config.preferences, verified=config.verify(KEY, generation=0), generation=0)
    before = dict(store.values)

    def fail(*args, **kwargs):
        raise OSError("failure")

    monkeypatch.setattr(repository, "update_sections", fail)
    with pytest.raises(NexusError, match="无法保存"):
        config.apply(config.preferences, verified=config.verify("replacement", generation=1), generation=1)
    assert config.generation == 1 and store.values == before
    assert config.client().validate() == config.account


def test_invalid_reference_never_reads_another_service(tmp_path):
    repository = ConfigRepository(
        tmp_path / "settings.ini", legacy_path=tmp_path / "legacy", credential_store=MemoryStore()
    )
    repository.update_sections({
        "nexus": {"credential_ref": CredentialRef().target_name, "account_id": 1, "name": "a", "generation": 2}
    })
    config = _config(repository, Transport())
    assert config.account is None and config.load_error
    with pytest.raises(NexusError):
        config.client()


def test_signed_links_cannot_be_stored_in_nonsecret_fields(tmp_path):
    repository = ConfigRepository(
        tmp_path / "settings.ini", legacy_path=tmp_path / "legacy", credential_store=MemoryStore()
    )
    link = "https://cdn.invalid/file?key=private&expires=1"
    config = _config(repository, Transport(response({"user_id": 45, "name": link})))
    with pytest.raises(NexusError) as failure:
        config.verify(KEY, generation=0)
    with pytest.raises(ValueError):
        NexusPreferences(download_dir=link)
    assert "private" not in str(failure.value) and not repository.path.exists()
