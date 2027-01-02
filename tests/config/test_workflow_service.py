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
def test_temporary_codex_never_replaces_the_api_service_or_embedding(tmp_path, provider):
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
    loaded.save_to_file()
    selected = LLMConfig.load_from_file(repository=repo, environment={})
    assert (selected.provider, selected.model, selected.api_key) == (provider, "api-model", "fixture-main")
    execution = workflow_config(selected, agent="codex")
    assert (execution.provider, execution.model, execution.max_concurrent) == ("codex", "", 2)
    assert not execution.api_key and not execution.base_url
    assert execution.embedding.api_key == "fixture-embedding"
    assert isinstance(create_llm_client(execution), CodexClient)
    assert "fixture-" not in repo.path.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="临时 Agent"):
        execution.save_to_file(repository=repo)
    assert repo.load().value("llm", "workflow_codex_model") is None
    selected.save_to_file()
    reverted = workflow_config(LLMConfig.load_from_file(repository=repo, environment={}))
    assert (reverted.provider, reverted.model, reverted.max_concurrent) == (provider, "api-model", 50)
    assert reverted.base_url == original.base_url and reverted.api_key == original.api_key
    assert execution.model == ""


def test_no_key_or_previous_model_is_needed_to_select_codex(tmp_path):
    repo = _repository(tmp_path)
    LLMConfig(max_concurrent=1).save_to_file(repository=repo)
    saved = LLMConfig.load_from_file(repository=repo, environment={"TRANSBRIDGE_LLM_API_KEY": "fixture-env"})
    assert saved.model == "" and saved.api_key == "fixture-env"
    active = workflow_config(saved, agent="codex")
    assert active.max_concurrent == 1 and active.model == "" and not active.api_key


def test_temporary_agent_recovery_keeps_no_model_or_endpoint():
    saved = LLMConfig(model="api-original", api_key="fixture")
    execution = workflow_config(saved, agent="codex")
    snapshot = execution_snapshot(execution)
    assert snapshot["provider"] == "codex" and not snapshot["model"]
    assert "workflow_codex_model" not in snapshot
    assert "fixture" not in repr(snapshot) and "api-original" not in repr(snapshot)
    restored = workflow_config(restore_execution_snapshot(saved, snapshot))
    assert not restored.api_key and not restored.base_url and not restored.model
    assert execution_signature(restored) == execution_signature(execution)


@pytest.mark.parametrize("agent", ["", "other", "CODEX"])
def test_unknown_agent_never_uses_an_api_key(agent):
    saved = LLMConfig(model="api", api_key="fixture")
    with pytest.raises(ValueError, match="Agent"):
        workflow_config(saved, agent=agent)
    assert saved.model == "api" and saved.api_key == "fixture"
