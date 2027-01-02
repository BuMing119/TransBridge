"""The workflow provider is independent of the API credential and task history."""

import pytest

from tests.contracts.config.test_unified_repository import _repository
from transbridge.application.translation.task_config_snapshot import (
    execution_signature,
    execution_snapshot,
    restore_execution_snapshot,
)
from transbridge.config.llm import EmbeddingConfig, LLMConfig, workflow_config
from transbridge.infra.codex_app_server import CodexClient
from transbridge.infra.llm_client import create_llm_client


@pytest.mark.parametrize("provider", ["openai_compatible", "anthropic"])
def test_saved_workflow_model_never_replaces_the_api_service_or_embedding(tmp_path, provider):
    repo = _repository(tmp_path)
    original = LLMConfig(
        provider=provider,
        base_url="https://example.test/translation",
        model="api-model",
        api_key="fixture-main",
        embedding=EmbeddingConfig(mode="api", api_key="fixture-embedding"),
        max_concurrent=50,
    )
    original.save_to_file(repository=repo)
    loaded = LLMConfig.load_from_file(repository=repo, environment={})
    assert workflow_config(loaded).model == "api-model"
    loaded.workflow_codex_model = "chatgpt-model"
    loaded.save_to_file()
    selected = LLMConfig.load_from_file(repository=repo, environment={})
    assert (selected.provider, selected.model, selected.api_key) == (provider, "api-model", "fixture-main")
    execution = workflow_config(selected)
    assert (execution.provider, execution.model, execution.max_concurrent) == ("codex", "chatgpt-model", 2)
    assert not execution.api_key and not execution.base_url and not execution.workflow_codex_model
    assert execution.embedding.api_key == "fixture-embedding"
    assert isinstance(create_llm_client(execution), CodexClient)
    assert "fixture-" not in repo.path.read_text(encoding="utf-8")
    selected.workflow_codex_model = ""
    selected.save_to_file()
    reverted = workflow_config(LLMConfig.load_from_file(repository=repo, environment={}))
    assert (reverted.provider, reverted.model, reverted.max_concurrent) == (provider, "api-model", 50)
    assert reverted.base_url == original.base_url and reverted.api_key == original.api_key
    assert execution.model == "chatgpt-model"


def test_no_key_or_previous_model_is_needed_to_select_codex(tmp_path):
    repo = _repository(tmp_path)
    LLMConfig(workflow_codex_model="codex-only", max_concurrent=1).save_to_file(repository=repo)
    saved = LLMConfig.load_from_file(repository=repo, environment={"TRANSBRIDGE_LLM_API_KEY": "fixture-env"})
    assert saved.model == "" and saved.api_key == "fixture-env"
    active = workflow_config(saved)
    assert active.max_concurrent == 1 and active.model == "codex-only" and not active.api_key


def test_global_preference_does_not_change_legacy_task_identity_or_override_a_pinned_model():
    current = LLMConfig(model="api-original", workflow_codex_model="new-choice")
    legacy = {key: value for key, value in vars(current).items() if key != "workflow_codex_model"}
    snapshot = execution_snapshot(current)
    assert snapshot == execution_snapshot(legacy)
    assert "workflow_codex_model" not in snapshot
    assert execution_signature(current) == execution_signature(legacy)
    pinned = LLMConfig(provider="codex", model="pinned", api_key="", base_url="")
    restored = restore_execution_snapshot(current, execution_snapshot(pinned))
    assert workflow_config(restored).model == "pinned"
    assert execution_signature(restored) == execution_signature(pinned)


@pytest.mark.parametrize("model", ["  ", "\nnot-valid", None])
def test_invalid_preference_never_uses_an_api_key(model):
    saved = LLMConfig(model="api", api_key="fixture", workflow_codex_model=model)
    with pytest.raises(ValueError, match="Codex"):
        workflow_config(saved)
    draft = workflow_config(saved, allow_incomplete=True)
    assert draft.provider == "codex" and not draft.model and not draft.api_key and not draft.base_url
    assert saved.model == "api" and saved.api_key == "fixture"
