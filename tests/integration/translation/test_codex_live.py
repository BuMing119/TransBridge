"""Opt-in smoke test using only synthetic text and a temporary, empty term store."""

import os
from threading import Event

import pytest

from tests.conftest import make_entry
from transbridge.ai_translator.translator import AutoTranslator, TranslatorConfig
from transbridge.application.translation import InMemoryTranslationCheckpointPort
from transbridge.config.llm import LLMConfig
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.infra.codex_app_server import list_models
from transbridge.infra.codex_app_server.output import CodexOutput


@pytest.mark.integration
@pytest.mark.llm
@pytest.mark.skipif(os.getenv("TRANSBRIDGE_CODEX_SMOKE") != "1", reason="Uses local Codex ChatGPT allowance")
def test_codex_translation_with_chatgpt_login(tmp_path, monkeypatch):
    models = list_models()
    model = next((model for model in models if model.is_default), models[0])
    monkeypatch.setattr(LLMConfig, "get_ai_translator_dir", staticmethod(lambda _stem: str(tmp_path)))
    config = LLMConfig(
        provider="codex",
        model=model.model,
        base_url="",
        max_concurrent=1,
        term_priority=["dynamic"],
        enable_semantic_match=False,
        enable_post_process=False,
    )
    collection = TranslationEntryCollection([
        make_entry("test-a", "Open the blue door and light the lantern.", context="BOOK:DESC")
    ])
    translator = AutoTranslator(
        TranslatorConfig(config, str(tmp_path / "synthetic.esp")),
        candidate_checkpoint=InMemoryTranslationCheckpointPort(),
    )
    deltas, chunks = [], []
    accept = CodexOutput.accept

    def observe(self, event):
        before = len(chunks)
        answer = accept(self, event)
        if event.get("method") == "item/agentMessage/delta":
            deltas.append(len(chunks) - before)
        return answer

    monkeypatch.setattr(CodexOutput, "accept", observe)
    result = translator.translate(
        collection, None, lambda *_: None, Event(), stream_callback=lambda _, chunk: chunks.append(chunk)
    )
    assert (result.success_count, result.failed_count) == (1, 0), result.failed_entries
    entry = next(iter(collection))
    assert entry.stage == 2 and "门" in entry.translation and "灯" in entry.translation
    assert entry.translation in "".join(chunks)
    print(
        f"Codex {model.model}, deltas={len(deltas)}, incremental callbacks={sum(deltas)}, "
        f"translation={entry.translation}"
    )
