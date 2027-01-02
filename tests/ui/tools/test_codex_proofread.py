"""Model routing through the task window's ordinary proofread and strict pipelines."""

from contextlib import contextmanager
import json
from threading import Event
from types import SimpleNamespace

import pytest

from transbridge.ai_translator.structured_schemas import (
    ARBITRATION_BATCH_OUTPUT_SCHEMA,
    POLISH_BATCH_OUTPUT_SCHEMA,
    PROOFREAD_OUTPUT_SCHEMA,
    QUALITY_GATE_BATCH_OUTPUT_SCHEMA,
    REFINEMENT_BATCH_OUTPUT_SCHEMA,
)
from transbridge.config.llm import LLMConfig, workflow_config
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.infra.codex_app_server import client
from transbridge.infra.llm_reasoning import ReasoningIntent
from transbridge.ui.tools.ai_translator.proofread_composition import build_proofread_pipeline
from transbridge.ui.tools.ai_translator.run_request_preparation import prepare_run_request


def _answer(schema, text):
    review = {"review_status": "revised", "review_reason": "修正动作"}
    if schema == PROOFREAD_OUTPUT_SCHEMA.schema:
        key = json.loads(text)["entries"][0]["entry_key"]
        return {"entry_key": key, "final_translation": "请打开窗户。", **review}
    item = {"entry_id": "one"}
    if schema == QUALITY_GATE_BATCH_OUTPUT_SCHEMA.schema:
        return {**item, "verdict": "fail", "reason": "动作相反", "issues": ["动作相反"]}
    if schema == REFINEMENT_BATCH_OUTPUT_SCHEMA.schema:
        return {
            **item,
            "refined_translation": "打开窗户。",
            "fixes_applied": [],
            "confidence": 0.9,
            "needs_arbitration": False,
            "note": "",
            **review,
        }
    if schema == POLISH_BATCH_OUTPUT_SCHEMA.schema:
        assert "打开窗户。" in text
        return {
            **item,
            "polished_translation": "请打开窗户。",
            "changes": [],
            "confidence": 0.9,
            "needs_arbitration": True,
            "note": "",
        }
    assert schema == ARBITRATION_BATCH_OUTPUT_SCHEMA.schema
    assert "请打开窗户。" in text
    return {
        **item,
        "verdict": "pass",
        "reason": "符合原意",
        "confidence": 0.9,
        "suggested_action": "接受",
        "alternatives": [],
        **review,
    }


@pytest.mark.parametrize("mode", ["polish", "mixed"])
@pytest.mark.parametrize("strategy", ["proofread", "strict"])
def test_codex_proofread_pipelines_use_actual_schema_and_scoped_reasoning(monkeypatch, mode, strategy):
    config = workflow_config(LLMConfig(pp_strategy=strategy, pp_enable_polish=True), agent="codex")
    entry = TranslationEntry("one", "one", "Open the window.", "关闭窗户。", 1, "BOOK:DESC")
    request = prepare_run_request("test", mode, config, [entry]).execution_request()
    calls = []

    @contextmanager
    def session(*, intent, cancelled, **_kwargs):
        assert "model" not in _kwargs and not cancelled.is_set()
        assert request.request_budget.snapshot().in_flight == 1
        thread = str(len(calls))
        events = []

        def call(method, params):
            assert method == "turn/start" and params["threadId"] == thread
            calls.append((params["outputSchema"], intent))
            result = _answer(params["outputSchema"], params["input"][0]["text"])
            item = {"type": "agentMessage", "id": "i", "text": json.dumps({"results": [result]})}
            turn = {"id": "t", "status": "completed", "items": [item]}
            events.append({"method": "turn/completed", "params": {"threadId": thread, "turn": turn}})
            return {"turn": {"id": "t"}}

        yield SimpleNamespace(
            rpc=SimpleNamespace(call=call, receive=events.pop), thread_id=thread, model="synthetic", effort=None
        )

    monkeypatch.setattr(client, "open_session", session)
    pipeline = build_proofread_pipeline(
        request.config,
        None,
        profile=request.spec.execution_profile,
        request_budget=request.request_budget,
        terminology_binding=request.terminology_binding,
        stop_event=Event(),
        pause_event=None,
        log_store=SimpleNamespace(write_chunk=lambda *_: None, close_channel=lambda *_: None),
    )
    candidate = pipeline.process([entry])[entry.id]
    direct = ReasoningIntent.PREFER_DIRECT
    if strategy == "proofread":
        assert calls == [(PROOFREAD_OUTPUT_SCHEMA.schema, direct)]
    else:
        assert calls == [
            (QUALITY_GATE_BATCH_OUTPUT_SCHEMA.schema, direct),
            (REFINEMENT_BATCH_OUTPUT_SCHEMA.schema, direct),
            (POLISH_BATCH_OUTPUT_SCHEMA.schema, direct),
            (ARBITRATION_BATCH_OUTPUT_SCHEMA.schema, ReasoningIntent.PREFER_LOW),
        ]
    assert candidate.accepted and candidate.polished_translation == "请打开窗户。"
    assert entry.translation == "关闭窗户。"
    assert request.request_budget.snapshot().in_flight == 0
