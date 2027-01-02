"""Ordinary translation via the Codex provider, with only model execution replaced."""

from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier, Event
from types import SimpleNamespace

import pytest

from tests.conftest import make_entry
from transbridge.ai_translator.project_terminology_runtime import freeze_project_terminology
from transbridge.ai_translator.shared_term_pool import SharedTermPool
from transbridge.ai_translator.structured_schemas import (
    PROOFREAD_OUTPUT_SCHEMA,
    TERM_EXTRACTION_OUTPUT_SCHEMA,
    TRANSLATION_OUTPUT_SCHEMA,
)
from transbridge.ai_translator.translator import AutoTranslator, TranslatorConfig
from transbridge.application.terminology.effective import EffectiveSnapshotStatus, EffectiveTerminologySnapshot
from transbridge.application.terminology.models import DecisionStatus, TermDecision
from transbridge.application.translation import InMemoryTranslationCheckpointPort
from transbridge.application.translation.ai_request_budget import AiRequestBudget, AiRequestCancelledError
from transbridge.config.llm import LLMConfig
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.infra.codex_app_server.client import CodexClient
from transbridge.infra.llm_reasoning import ReasoningIntent
from transbridge.infra.llm_structured_outputs import extract_structured_output_directive, validate_structured_output


@pytest.fixture
def pipeline(monkeypatch, tmp_path):
    monkeypatch.setattr(LLMConfig, "get_ai_translator_dir", staticmethod(lambda _stem: str(tmp_path)))
    pool = SharedTermPool("project", "variant", "zh_CN", path=tmp_path / "pool.json")
    budget = AiRequestBudget(2)
    calls = []

    def build(respond, *, batch_tokens=2000, review=False, binding=None):
        config = LLMConfig(
            provider="codex",
            model="synthetic",
            api_key="",
            base_url="",
            max_concurrent=budget.max_in_flight,
            max_tokens_per_batch=batch_tokens,
            term_priority=["dynamic"],
            enable_semantic_match=False,
            enable_post_process=review,
        )

        def run(self, messages, max_tokens, chunk_callback, intent):
            clean, schema = extract_structured_output_directive(messages)
            calls.append((intent, budget.snapshot().in_flight))
            return respond(schema, clean[-1]["content"], chunk_callback)

        monkeypatch.setattr(CodexClient, "_run", run)
        return AutoTranslator(
            TranslatorConfig(config, str(tmp_path / "fixture.esp")),
            candidate_checkpoint=InMemoryTranslationCheckpointPort(),
            postprocess_root=tmp_path / "review",
            shared_term_pool=pool,
            generated_term_plugin_id="fixture.esp",
            request_budget=budget,
            **(binding.translator_kwargs() if binding else {}),
        )

    yield build, pool, budget
    assert calls and all(intent is ReasoningIntent.PREFER_DIRECT and 0 < active <= 2 for intent, active in calls)
    assert budget.snapshot().in_flight == budget.snapshot().waiting == budget.snapshot().preparing == 0


def _entries(content):
    return json.loads(content.split("<translation_entries>")[1].split("</translation_entries>")[0])


def _stream(callback, key, text):
    response = json.dumps({"results": [{"entry_id": key, "translation": text}]}, ensure_ascii=False)
    callback(response[:-2])
    callback(response[-2:])
    return response


def test_quest_waits_for_extraction_while_other_quest_translates(pipeline):
    build, pool, budget = pipeline
    collection = TranslationEntryCollection([
        make_entry("first", "Visit Glimmerdale.", context="INFO:NAM1|quest-a"),
        make_entry("next", "Leave Glimmerdale.", context="INFO:NAM1|quest-a"),
        make_entry("other", "Cross the river.", context="INFO:NAM1|quest-b"),
    ])
    translations = {"first": "前往微光谷。", "next": "离开微光谷。", "other": "渡河。"}
    overlap = Barrier(2, timeout=5)
    before_publication = []
    sent = {}
    extractions = []

    def respond(schema, content, callback):
        if schema == TERM_EXTRACTION_OUTPUT_SCHEMA:
            extractions.append(content)
            if "Visit Glimmerdale." in content:
                overlap.wait()
                return '{"results":[{"term":"Glimmerdale","translation":"微光谷"}]}'
            return '{"results":[]}'
        assert schema == TRANSLATION_OUTPUT_SCHEMA
        ((key, item),) = _entries(content).items()
        sent[key] = item
        if key == "other":
            overlap.wait()
        reply = _stream(callback, key, translations[key])
        if key == "first":
            before_publication.append((pool.revision, [entry.translation for entry in collection]))
        return reply

    # Force one entry per batch without substituting a custom planner.
    result = build(respond, batch_tokens=1).translate(collection, None, lambda *_: None, Event())

    assert (result.success_count, result.failed_count, result.new_dynamic_terms) == (3, 0, 1)
    assert budget.snapshot().peak_in_flight == 2
    assert before_publication == [(0, ["", "", ""])]
    assert len(extractions) == 3
    assert sent["next"]["terms"] == {"Glimmerdale": "微光谷"}
    assert {row.key: row.translation for row in collection} == translations


def test_waiting_request_refreshes_generated_terms_only_and_keeps_frozen_authority(pipeline, monkeypatch):
    build, pool, budget = pipeline
    source = "Bring the Lantern to Glimmerdale."
    collection = TranslationEntryCollection([make_entry("page", source, context="BOOK:DESC")])
    sent = []

    def published(version, text):
        term = TermDecision("id", "project", "variant", "Lantern", "lantern", text, status=DecisionStatus.ADOPTED)
        return EffectiveTerminologySnapshot(
            "project", "variant", EffectiveSnapshotStatus.READY, version, f"digest-{version}", (term,)
        )

    current = published("v1", "提灯")
    adapter = SimpleNamespace(effective_snapshot=lambda _context: current)
    owner = SimpleNamespace(
        active_version_identity=("project", "variant"), effective_terminology_factory=lambda *_: adapter
    )
    binding = freeze_project_terminology(owner)

    def respond(schema, content, callback):
        assert schema == TRANSLATION_OUTPUT_SCHEMA
        sent.append(_entries(content)["page"])
        return _stream(callback, "page", "带着提灯前往微光谷。")

    translator = build(respond, binding=binding)
    ready = Event()
    acquire = budget.acquire

    def await_slot(**kwargs):
        ready.set()
        return acquire(**kwargs)

    with ThreadPoolExecutor(max_workers=1) as workers:
        with budget.acquire(), budget.acquire():
            monkeypatch.setattr(budget, "acquire", await_slot)
            future = workers.submit(translator.translate, collection, None, lambda *_: None, Event())
            assert ready.wait(5)
            assert sent == []
            current = published("v2", "灯笼")
            pool.publish([("Glimmerdale", "微光谷", "auto_dialogue", ""), ("Lantern", "旧灯", "auto_name", "")])
        assert future.result(timeout=5).success_count == 1
    assert sent == [{"source": source, "terms": {"Glimmerdale": "微光谷", "Lantern": "提灯"}}]


def test_missing_results_retry_only_unanswered_entries_then_review_both(pipeline):
    build, _, _ = pipeline
    collection = TranslationEntryCollection([
        make_entry("page1", "Open the gate.", context="BOOK:DESC"),
        make_entry("page2", "Take the key.", context="BOOK:DESC"),
    ])
    requested = []
    reviewed = []

    def respond(schema, content, callback):
        if schema == TRANSLATION_OUTPUT_SCHEMA:
            keys = tuple(_entries(content))
            requested.append(keys)
            return _stream(callback, keys[0], {"page1": "开门。", "page2": "拿钥匙。"}[keys[0]])
        assert schema == PROOFREAD_OUTPUT_SCHEMA
        entries = json.loads(content)["entries"]
        reviewed.append([item["current_translation"] for item in entries])
        return json.dumps({
            "results": [
                {
                    "entry_key": item["entry_key"],
                    "final_translation": "请" + item["current_translation"],
                    "review_status": "revised",
                    "review_reason": "调整语气。",
                }
                for item in entries
            ]
        })

    result = build(respond, review=True).translate(collection, None, lambda *_: None, Event())
    assert (result.success_count, result.failed_count) == (2, 0)
    assert requested == [("page1", "page2"), ("page2",)]
    assert reviewed == [["开门。", "拿钥匙。"]]
    assert [row.translation for row in collection] == ["请开门。", "请拿钥匙。"]


def test_invalid_final_schema_discards_complete_streamed_items(pipeline):
    build, pool, _ = pipeline
    entry = make_entry("name", "Glimmerdale", context="LCTN:FULL")
    collection = TranslationEntryCollection([entry])
    chunks = []

    def respond(schema, content, callback):
        assert schema == TRANSLATION_OUTPUT_SCHEMA
        text = '{"results":[{"entry_id":"name","translation":"微光谷"}],"unexpected":1}'
        callback(text)
        return validate_structured_output(text, schema)

    result = build(respond).translate(
        collection, None, lambda *_: None, Event(), stream_callback=lambda _, text: chunks.append(text)
    )
    assert any("微光谷" in chunk for chunk in chunks)
    assert (result.success_count, result.failed_count) == (0, 1)
    assert collection.get(entry.identity).translation == ""
    assert pool.revision == 0


def test_stop_after_streamed_item_never_commits_or_starts_quest_successor(pipeline):
    build, pool, _ = pipeline
    first = make_entry("first", "Visit Glimmerdale.", context="INFO:NAM1|quest")
    second = make_entry("next", "Leave Glimmerdale.", context="INFO:NAM1|quest")
    collection = TranslationEntryCollection([first, second])
    stop = Event()
    sent = []

    def respond(schema, content, callback):
        assert schema == TRANSLATION_OUTPUT_SCHEMA
        sent.extend(_entries(content))
        _stream(callback, "first", "前往微光谷。")
        stop.set()
        raise AiRequestCancelledError("turn interrupted")

    result = build(respond, batch_tokens=1).translate(collection, None, lambda *_: None, stop)
    assert sent == ["first"]
    assert result.entry_outcomes[first.identity].status == "cancelled"
    assert result.entry_outcomes[second.identity].status == "not_started"
    assert not any(row.translation for row in collection)
    assert pool.revision == 0
