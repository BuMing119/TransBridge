"""Use the production terminology workflows with synthetic Codex turns."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
import json
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

from tests.application.terminology.test_build import _entry
from tests.infra.test_terminology_conflict_judge import _inputs, _response as judgment
from tests.infra.test_terminology_occurrence_aligner import _request, _response as alignment
from tests.integration.bootstrap import test_terminology_llm_build as llm_build
from transbridge.application.contracts import OperationOutcome
from transbridge.application.terminology.conflict_judgment import ConflictJudgmentCancelled
from transbridge.application.terminology.models import ConflictStatus, LlmExtractionStatus
from transbridge.application.terminology.query_control import QueryCancellation, QueryCancelled
from transbridge.bootstrap.terminology_alignment import prepare_alignment
from transbridge.config.llm import LLMConfig
from transbridge.infra import llm_client, terminology_conflict_judge
from transbridge.infra.codex_app_server import client
from transbridge.infra.llm_reasoning import ReasoningIntent
from transbridge.infra.project_terminology_llm import PROJECT_TERMINOLOGY_SCHEMA
from transbridge.infra.terminology_conflict_judge import JUDGMENT_SCHEMA
from transbridge.infra.terminology_occurrence_aligner import ALIGNMENT_SCHEMA

pytestmark = pytest.mark.integration
workflow = llm_build.workflow


@pytest.fixture
def turns(monkeypatch):
    calls = []

    def open_session(*, model, intent, **kwargs):
        assert intent is ReasoningIntent.PREFER_DIRECT
        return nullcontext(SimpleNamespace(model=model, effort="low"))

    def turn(session, text, schema, callback):
        calls.append((session.model, schema))
        if schema == PROJECT_TERMINOLOGY_SCHEMA:
            evidence = json.loads(text[text.index("[") :])
            return json.dumps({
                "results": [{"evidence_id": evidence[0]["evidence_id"], "term": "Whiterun", "translation": "白漫城"}]
            })
        if schema == JUDGMENT_SCHEMA:
            return judgment(conflict_group_id=json.loads(text)["conflict_group_id"])
        if schema == ALIGNMENT_SCHEMA:
            return alignment(entry_key=json.loads(text)["entry_key"])
        pytest.fail("unexpected schema")

    def forbid_api(**kwargs):
        pytest.fail("Codex tasks must never select an API transport")

    monkeypatch.setattr(llm_client, "OpenAICompatibleClient", forbid_api)
    monkeypatch.setattr(llm_client, "AnthropicClient", forbid_api)
    monkeypatch.setattr(client, "open_session", open_session)
    monkeypatch.setattr(client, "_turn", turn)
    return calls


def test_extraction_reuses_matching_model_cache_but_rejudges_each_build(workflow, turns):
    harness, inputs, config, _ = workflow
    inputs._client_factory = None
    config.workflow_codex_model = "synthetic"
    config.api_key = config.model = config.base_url = ""
    harness.parser.entries["source-a"] += (
        _entry("source-a", "name", "Cyrodilic", "西罗帝尔"),
        _entry("source-a", "language", "Cyrodilic", "西罗帝尔语"),
    )
    rules = inputs.capture_build_input(harness.context, config={"llm_enabled": False})
    assert rules.value.extraction is None and not turns
    for _ in range(2):
        draft = llm_build.build(harness, inputs)
        assert {item.translation for item in draft.decisions} == {"白漫城", "西罗帝尔"}
        latest = harness.repository.latest_build("project-1", "main")
        assert latest.conflicts[0].status is ConflictStatus.EQUIVALENT
    assert turns == [
        ("synthetic", PROJECT_TERMINOLOGY_SCHEMA),
        ("synthetic", JUDGMENT_SCHEMA),
        ("synthetic", JUDGMENT_SCHEMA),
    ]
    config.workflow_codex_model = "second"
    llm_build.build(harness, inputs)
    assert turns[3:] == [("second", PROJECT_TERMINOLOGY_SCHEMA), ("second", JUDGMENT_SCHEMA)]


def test_failed_codex_extraction_is_partial_without_api_fallback(workflow, turns, monkeypatch):
    harness, inputs, config, _ = workflow
    inputs._client_factory = None
    config.workflow_codex_model = "synthetic"

    def unavailable(**kwargs):
        raise RuntimeError("no ChatGPT account")

    monkeypatch.setattr(client, "open_session", unavailable)
    assert not llm_build.build(harness, inputs).decisions
    latest = harness.repository.latest_build("project-1", "main")
    assert latest.llm_status is LlmExtractionStatus.PARTIAL
    with pytest.raises(ValueError):
        latest.require_publishable()
    assert not turns


@pytest.mark.parametrize(("configured", "limit"), [(1, 1), (100, 2)])
def test_judgment_inherits_captured_model_and_concurrency(workflow, turns, monkeypatch, configured, limit):
    harness, inputs, config, _ = workflow
    inputs._client_factory = None
    config.workflow_codex_model = "synthetic"
    config.max_concurrent = configured
    captured = inputs.capture_build_input(harness.context, config={"llm_enabled": True}).value
    config.workflow_codex_model = ""
    prepared = captured.extraction
    assert prepared.display_label == "codex / synthetic"
    assert prepared.identity["settings"]["base_url"] == ""
    assert config.api_key and config.base_url and config.max_concurrent == configured
    limits = []
    executor = terminology_conflict_judge.BatchExecutor

    def pool(capacity):
        limits.append(capacity)
        return executor(capacity)

    monkeypatch.setattr(terminology_conflict_judge, "BatchExecutor", pool)
    group, evidence = _inputs()
    groups = tuple(replace(group, conflict_group_id=f"group-{index}") for index in range(3))
    result = prepared.conflict_judge(progress=None).judge(groups, evidence)
    assert limits == [limit]
    assert turns == [("synthetic", JUDGMENT_SCHEMA)] * 3
    assert [item.conflict_group_id for item in result] == [group.conflict_group_id for group in groups]
    assert all(item.canonical_translation == "西罗帝尔" for item in result)


def test_alignment_without_api_key_or_endpoint_uses_frozen_codex_model(turns):
    config = LLMConfig(workflow_codex_model="synthetic", base_url="", max_tokens_per_batch=10000)
    prepared = prepare_alignment(config_loader=lambda: config)
    config.workflow_codex_model = ""
    assert not turns
    with prepared.open() as service:
        (decision,) = service.resolve_many((_request(),))
    assert decision.certain and decision.selected_ids == (0,)
    assert turns == [("synthetic", ALIGNMENT_SCHEMA)]


def test_codex_still_requires_model_before_capture_or_alignment(workflow, turns):
    harness, inputs, config, _ = workflow
    config.provider, config.model = "codex", " "
    result = inputs.capture_build_input(harness.context, config={"llm_enabled": True})
    assert result.outcome is OperationOutcome.FAILED
    assert "Codex" in result.diagnostics[0].message
    with pytest.raises(ValueError, match="Codex"):
        prepare_alignment(config_loader=lambda: config)
    assert not turns


@pytest.mark.parametrize("stage", ["alignment", "judgment"])
def test_cancellation_reaches_active_codex_requests_and_discards_late_results(workflow, turns, monkeypatch, stage):
    harness, inputs, config, _ = workflow
    inputs._client_factory = None
    config.workflow_codex_model = "synthetic"
    config.max_tokens_per_batch = 10000
    token = QueryCancellation()
    entered, interrupted = Event(), Event()

    def blocked(*, cancelled, **kwargs):
        entered.set()
        deadline = monotonic() + 3
        while not cancelled.is_set() and monotonic() < deadline:
            sleep(0.01)
        if cancelled.is_set():
            interrupted.set()
        raise RuntimeError("interrupted")

    monkeypatch.setattr(client, "open_session", blocked)

    def run():
        if stage == "alignment":
            with prepare_alignment(config_loader=lambda: config).open() as service:
                return service.resolve_many((_request(),), cancellation=token)
        prepared = inputs.capture_build_input(harness.context, config={"llm_enabled": True}).value.extraction
        group, evidence = _inputs()
        return prepared.conflict_judge(progress=None).judge((group,), evidence, cancellation=token)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(run)
        assert entered.wait(3)
        token.cancel()
        with pytest.raises(QueryCancelled if stage == "alignment" else ConflictJudgmentCancelled):
            future.result(timeout=5)
    assert interrupted.is_set() and not turns
