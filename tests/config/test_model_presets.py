"""Shared model presets are independent of workflow profiles and of the default token."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json

import pytest

from tests.config.preset_support import preset_repository
from transbridge.application.translation.task_config_snapshot import execution_snapshot
from transbridge.config.llm import LLMConfig
from transbridge.config.model_presets import ModelPreset, ModelPresetError, ModelPresetStore
from transbridge.config.paratranz_credentials import SecretValue
from transbridge.config.repository import ConfigRepository

A = ModelPreset(name="快速", account="review", base_url="https://a.example/v1", model="one", allow_subtasks=True)
B = replace(A, name="精校", base_url="https://b.example/v1", purpose="适合语气与上下文")


def _resolve(store, choice):
    return store.resolve(choice.preset_id, choice.revision)


def test_scoped_credentials_survive_environment_and_other_settings_saves(tmp_path, monkeypatch):
    repo = preset_repository(tmp_path)
    monkeypatch.setenv("TRANSBRIDGE_LLM_API_KEY", "synthetic-global")
    single = LLMConfig.load_from_file(repository=repo)
    single.model = "single"
    single.save_to_file()
    store = single.model_preset_store()
    fallback = store.catalog().choices[0]
    assert _resolve(store, fallback).api_key == "synthetic-global"
    first = store.save(A, api_key="synthetic-A", expected_revision=1, default=True)
    second = store.save(B, api_key="synthetic-B", expected_revision=2)
    with pytest.raises(ModelPresetError):
        _resolve(store, fallback)
    one, two = store.catalog().choices
    assert one.account_id != two.account_id
    with pytest.raises(ModelPresetError):
        store.resolve(one.preset_id, one.revision, account_id=two.account_id)
    assert store.catalog().default_id == first.preset_id
    store.save(second, expected_revision=3, api_key="synthetic-updated-B")
    single.save_to_file()
    assert _resolve(store, one).api_key == "synthetic-A"
    with pytest.raises(ModelPresetError):
        _resolve(store, two)
    monkeypatch.delenv("TRANSBRIDGE_LLM_API_KEY")
    reopened = ModelPresetStore(repo)
    one, two = reopened.catalog(for_subtasks=True).choices
    assert [_resolve(reopened, x).api_key for x in (one, two)] == ["synthetic-A", "synthetic-updated-B"]
    assert "synthetic-" not in repo.path.read_text(encoding="utf-8") + repr(_resolve(reopened, two))
    assert "synthetic-" not in json.dumps(execution_snapshot(_resolve(reopened, two)))
    assert not any(word in repr(reopened.catalog()) for word in ("synthetic-", ".example", "review", "credential"))


def test_shared_account_rotation_limits_and_delete_preserve_other_accounts(tmp_path):
    repo = preset_repository(tmp_path)
    store = ModelPresetStore(repo, environment={})
    a = store.save(A, api_key="first-secret", default=True, expected_revision=0)
    alternate = store.save(replace(A, name="私人", model="two", allow_subtasks=False), expected_revision=1)
    third = store.save(replace(A, name="另一账户", account="other"), api_key="third-secret", expected_revision=2)
    one, two, three = store.catalog().choices
    assert one.account_id == two.account_id != three.account_id
    assert tuple(c.name for c in store.catalog(for_subtasks=True).choices) == ("快速", "另一账户")
    with pytest.raises(ModelPresetError):
        store.resolve(two.preset_id, two.revision, for_subtasks=True)
    store.save(replace(a, max_concurrent=3), api_key="first-rotated", expected_revision=3)
    for previous in (one, two):
        with pytest.raises(ModelPresetError):
            _resolve(store, previous)
    one, two, _ = store.catalog().choices
    assert all(_resolve(store, item).max_concurrent == 3 for item in (one, two))
    assert _resolve(store, two).api_key == "first-rotated"
    assert _resolve(store, three).api_key == "third-secret"
    assert len(repo.credential_store.values) == 2
    with pytest.raises(ModelPresetError, match="默认"):
        store.delete(a.preset_id, expected_revision=4)
    store.delete(a.preset_id, replacement_id=third.preset_id, expected_revision=4)
    assert store.catalog().default_id == third.preset_id
    assert _resolve(store, two).api_key == "first-rotated"
    store.delete(alternate.preset_id, expected_revision=5)
    assert len(repo.credential_store.values) == 1
    assert store.save(A, api_key="fresh", expected_revision=6).preset_id != a.preset_id


def test_rename_permissions_and_option_versions(tmp_path):
    store = ModelPresetStore(preset_repository(tmp_path))
    original = store.save(A, api_key="synthetic-A", expected_revision=0)
    choice = store.catalog().choices[0]
    renamed = store.save(replace(original, name="别名", purpose="术语", allow_subtasks=False), expected_revision=1)
    assert renamed.preset_id == original.preset_id
    assert _resolve(store, choice).model == "one"
    with pytest.raises(ModelPresetError):
        store.resolve(choice.preset_id, choice.revision, for_subtasks=True)
    store.save(replace(renamed, assistant_context_window=20480, max_output_tokens=800), expected_revision=2)
    with pytest.raises(ModelPresetError):
        _resolve(store, choice)
    before_disable = store.catalog().choices[0]
    store.save(replace(renamed, enabled=False), expected_revision=3)
    assert store.catalog().choices == ()
    with pytest.raises(ModelPresetError, match="启用"):
        store.prepare_test(store.load().presets[0], expected_revision=4)
    store.save(renamed, expected_revision=4)
    with pytest.raises(ModelPresetError):
        _resolve(store, before_disable)


@pytest.mark.parametrize("change", [{"account": "other"}, {"base_url": B.base_url}, {"provider": "anthropic"}])
def test_move_requires_credentials_and_missing_key_never_borrows_global(tmp_path, change):
    repo = preset_repository(tmp_path)
    store = ModelPresetStore(repo, environment={"TRANSBRIDGE_LLM_API_KEY": "global"})
    first = store.save(A, api_key="synthetic-A", expected_revision=0)
    changed = replace(first, **change)
    for action in (store.save, store.prepare_test):
        with pytest.raises(ModelPresetError, match="密钥"):
            action(changed, expected_revision=1)
    assert store.prepare_test(changed, expected_revision=1, api_key="draft-B").api_key == "draft-B"
    choice = store.catalog().choices[0]
    assert _resolve(store, choice).api_key == "synthetic-A"
    repo.credential_store.set(first.credential_ref, SecretValue("externally-replaced"))
    with pytest.raises(ModelPresetError):
        _resolve(store, choice)
    repo.credential_store.delete(first.credential_ref)
    assert store.catalog().choices == ()
    with pytest.raises(ModelPresetError, match="密钥"):
        store.prepare_test(first, expected_revision=1)
    with pytest.raises(ModelPresetError, match="密钥"):
        _resolve(store, choice)


def test_missing_key_only_excludes_its_own_account(tmp_path):
    repo = preset_repository(tmp_path)
    store = ModelPresetStore(repo, environment={"TRANSBRIDGE_LLM_API_KEY": "global"})
    first = store.save(A, api_key="synthetic-A", expected_revision=0, default=True)
    store.save(B, api_key="synthetic-B", expected_revision=1)
    repo.credential_store.delete(first.credential_ref)
    catalog = store.catalog()
    assert catalog.default_id == "" and [item.name for item in catalog.choices] == ["精校"]
    assert _resolve(store, catalog.choices[0]).api_key == "synthetic-B"


def test_manually_edited_endpoint_cannot_access_original_secret(tmp_path):
    repo = preset_repository(tmp_path)
    store = ModelPresetStore(repo)
    store.save(A, api_key="synthetic-A", expected_revision=0, default=True)
    old_binding = store.catalog().choices[0]
    raw = repo.load().value("assistant_models", "directory")
    repo.update_sections({"assistant_models": {"directory": raw.replace(A.base_url, B.base_url)}})
    assert not store.catalog().choices
    with pytest.raises(ModelPresetError):
        _resolve(store, old_binding)


@pytest.mark.parametrize(
    "fields",
    [
        {"name": "  "},
        {"name": " 快速 "},
        {"model": ""},
        {"account": ""},
        {"base_url": "https://user:pass@example.com"},
        {"base_url": "https://example.com?token=leak"},
        {"base_url": ""},
        {"provider": "unknown"},
        {"purpose": "https://secret.example"},
        {"purpose": r"C:\projects\folder"},
        {"purpose": "synthetic-A"},
        {"max_concurrent": 0},
        {"assistant_context_window": -1},
        {"max_output_tokens": True},
    ],
)
def test_invalid_edit_is_rejected_before_credentials_change(tmp_path, fields):
    repo = preset_repository(tmp_path)
    store = ModelPresetStore(repo)
    store.save(A, api_key="synthetic-A", expected_revision=0)
    with pytest.raises(ModelPresetError):
        store.save(replace(B, **fields), api_key="synthetic-A", expected_revision=1)
    assert len(store.load().presets) == len(repo.credential_store.values) == 1


def test_failed_writes_do_not_replace_live_credentials_or_settings(tmp_path):
    repo = preset_repository(tmp_path)
    store = ModelPresetStore(repo)
    first = store.save(A, api_key="synthetic-A", expected_revision=0)
    before = repo.path.read_bytes()
    choice = store.catalog().choices[0]

    def fail_replace(_source, _destination):
        raise OSError("test replacement failure")

    for fail_write in (True, False):
        repo.credential_store.fail_write = fail_write
        failing = ConfigRepository(repo.path, credential_store=repo.credential_store, replace_func=fail_replace)
        with pytest.raises(ModelPresetError, match="保存"):
            ModelPresetStore(failing).save(first, api_key="uncommitted-key", expected_revision=1)
        assert repo.path.read_bytes() == before
        assert len(repo.credential_store.values) == 1
        assert _resolve(store, choice).api_key == "synthetic-A"


def test_concurrent_updates_only_publish_one_matching_key(tmp_path):
    repo = preset_repository(tmp_path)
    store = ModelPresetStore(repo)
    first = store.save(A, api_key="first-secret", expected_revision=0)

    def update(name):
        try:
            store.save(replace(first, model=name), api_key=f"key-{name}", expected_revision=1)
        except ModelPresetError as exc:
            assert "其他窗口" in str(exc)
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(update, ("model-A", "model-B"))) == [False, True]
    saved = _resolve(store, store.catalog().choices[0])
    assert saved.api_key == f"key-{saved.model}"
    assert len(repo.credential_store.values) == 1


def test_failed_verification_never_deletes_a_published_key(tmp_path, monkeypatch):
    repo = preset_repository(tmp_path)
    store = ModelPresetStore(repo)
    publish = repo.update_sections

    def fail_verification(*args, **kwargs):
        publish(*args, **kwargs)
        raise OSError("test readback failure")

    monkeypatch.setattr(repo, "update_sections", fail_verification)
    with pytest.raises(ModelPresetError, match="保存"):
        store.save(A, api_key="synthetic-A", expected_revision=0)
    assert _resolve(store, store.catalog().choices[0]).api_key == "synthetic-A"


def test_anthropic_empty_address_is_bound_to_official_host_without_environment_redirection(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://proxy.example")
    store = ModelPresetStore(preset_repository(tmp_path))
    preset = replace(A, provider="anthropic", base_url="")
    saved = store.save(preset, api_key="synthetic-A", expected_revision=0)
    assert saved.base_url == "https://api.anthropic.com"
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://changed.example")
    assert _resolve(store, store.catalog().choices[0]).base_url == saved.base_url


def test_unknown_directory_version_fails_closed(tmp_path):
    repo = preset_repository(tmp_path)
    raw = json.dumps({"version": 2, "presets": [], "default_id": ""})
    repo.update_sections({"assistant_models": {"directory": raw}})
    store = ModelPresetStore(repo)
    with pytest.raises(ModelPresetError):
        store.catalog()
    with pytest.raises(ModelPresetError):
        store.save(A, api_key="synthetic-A", expected_revision=1)
    assert repo.load().value("assistant_models", "directory") == raw
