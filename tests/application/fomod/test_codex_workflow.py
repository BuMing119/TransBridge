"""Exercise FOMOD archives through real Codex routing, replacing only the local server."""

from contextlib import contextmanager
import json
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from tests.plugin_fixtures import write_plugin
from transbridge.ai_translator.structured_schemas import TRANSLATION_OUTPUT_SCHEMA
from transbridge.application.fomod.review import ReviewOptions
from transbridge.application.tasks import TaskCancelled
from transbridge.config.llm import LLMConfig
from transbridge.fomod.pipeline import FomodPipeline
from transbridge.infra import llm_client
from transbridge.infra.codex_app_server import CodexError, client
from transbridge.infra.llm_reasoning import ReasoningIntent
from transbridge.parser.plugin_parser import PluginParser


@pytest.fixture
def installer(tmp_path, monkeypatch):
    source = tmp_path / "input.zip"
    with ZipFile(source, "w") as archive:
        archive.write(write_plugin(tmp_path / "Sample.esp", [(0x800, "Guard", "Guard")]), "Sample.esp")
        archive.writestr("fomod/ModuleConfig.xml", "<config><moduleName>Options</moduleName></config>")
        archive.writestr("fomod/info.xml", "<fomod><Name>Armor</Name><Description>Open %s</Description></fomod>")
    config = LLMConfig(
        provider="anthropic",
        model="api-model",
        base_url="https://api.example.invalid/v1",
        api_key="private",
        workflow_codex_model="local-model",
        target_lang="ja_JP",
        term_priority=["dynamic"],
        enable_semantic_match=False,
        enable_post_process=False,
    )
    monkeypatch.setattr(LLMConfig, "get_ai_translator_dir", staticmethod(lambda _stem: str(tmp_path / "terms")))
    create = llm_client.create_llm_client

    def factory(settings):
        assert settings.provider == "codex" and settings.model == "local-model"
        assert not settings.api_key and not settings.base_url
        assert settings.target_lang == "zh_CN" and settings.max_concurrent == 2
        return create(settings)

    @contextmanager
    def open_session(**params):
        assert params["intent"] == ReasoningIntent.PREFER_DIRECT and params["model"] == "local-model"
        assert "private" not in params["instructions"]
        yield SimpleNamespace(effort="low", **params)

    monkeypatch.setattr(llm_client, "create_llm_client", factory)
    monkeypatch.setattr(client, "open_session", open_session)
    return config, str(source), str(tmp_path / "result.zip")


def _reply(session, text, schema, callback):
    if schema == TRANSLATION_OUTPUT_SCHEMA:
        entries = json.loads(text.split("<translation_entries>")[1].split("</translation_entries>")[0])
        [(key, entry)] = entries.items()
        assert entry["source"] == "Guard"
        response = json.dumps({"results": [{"entry_id": key, "translation": "守卫"}]}, ensure_ascii=False)
    else:
        assert schema.name == "transbridge_fomod_installer_v1"
        assert "results array" in session.instructions and "zh_CN" in session.instructions
        translations = {"Options": "选项", "Armor": "护甲", "Open %s": "打开 %s"}
        entries = [
            {"id": field["id"], "translation": translations[field["original"]]} for field in json.loads(text)["fields"]
        ]
        response = json.dumps({"results": entries}, ensure_ascii=False)
    callback(response)
    return response


def test_archive_uses_one_frozen_workflow_for_plugin_and_xml(tmp_path, installer, monkeypatch):
    config, source, output = installer
    pipeline = FomodPipeline(llm_config=config, dictionary_base_dir=tmp_path / "tm")
    assert config.api_key == "private" and config.model == "api-model" and config.max_concurrent == 100
    config.workflow_codex_model = ""
    monkeypatch.setattr(client, "_turn", _reply)
    report = pipeline.run(source, output, target_lang="zh_CN").review
    assert report.status == "published" and [row.source for row in report.rows] == ["ai"] * 4
    with ZipFile(output) as archive:
        assert "选项" in archive.read("fomod/ModuleConfig.xml").decode()
        assert "打开 %s" in archive.read("fomod/info.xml").decode()
        plugin = archive.extract("Sample.esp", tmp_path / "translated")
    assert [row.original for row in PluginParser().parse_plugin(Path(plugin))] == ["守卫"]
    with ZipFile(source) as archive:
        assert b"Open %s" in archive.read("fomod/info.xml")


def test_installer_retry_preserves_good_fields_in_a_partially_invalid_reply(installer, monkeypatch):
    config, source, output = installer
    pipeline = FomodPipeline(llm_config=config)
    batches = []

    def respond(session, text, schema, callback):
        fields = [field["original"] for field in json.loads(text)["fields"]]
        batches.append(fields)
        if fields == ["Armor", "Open %s"]:
            return '{"results":[{"id":0,"translation":"护甲"},{"id":1,"translation":"错","extra":true}]}'
        return _reply(session, text, schema, callback)

    monkeypatch.setattr(client, "_turn", respond)
    options = ReviewOptions(scope="xml", review_before_publish=True)
    report = pipeline.run(source, output, target_lang="zh_CN", options=options).review
    assert [(row.source, row.translation) for row in report.rows] == [("ai", "选项"), ("ai", "护甲"), ("failed", "")]
    retried = pipeline.run(source, output, target_lang="zh_CN", options=report.resume(retry_failed=True)).review
    assert batches == [["Options"], ["Armor", "Open %s"], ["Open %s"]]
    assert retried.rows[-1].translation == "打开 %s" and not Path(output).exists()


def test_installer_codex_error_stops_later_batches_without_revealing_payload(installer, monkeypatch):
    config, source, output = installer
    calls = []

    def reject(session, text, schema, callback):
        calls.append(text)
        raise CodexError("payload")

    monkeypatch.setattr(client, "_turn", reject)
    options = ReviewOptions(scope="xml", review_before_publish=True)
    report = FomodPipeline(llm_config=config).run(source, output, target_lang="zh_CN", options=options).review
    assert len(calls) == 1 and len(report.rows) == 3
    assert all(r.source == "failed" and "Codex" in r.reason and "payload" not in r.reason for r in report.rows)
    assert not Path(output).exists()


def test_cancel_reaches_active_installer_turn_before_publication(installer, monkeypatch):
    config, source, output = installer
    stop = Event()
    observed = []

    def cancel(session, text, schema, callback):
        stop.set()
        observed.append(session.cancelled.is_set())
        return _reply(session, text, schema, callback)

    monkeypatch.setattr(client, "_turn", cancel)
    with pytest.raises(TaskCancelled):
        FomodPipeline(llm_config=config).run(
            source, output, target_lang="zh_CN", options=ReviewOptions(scope="xml"), stop_event=stop
        )
    assert observed == [True] and not Path(output).exists()


def test_installer_respects_explicit_codex_output_limit(installer, monkeypatch):
    config, source, output = installer
    config.max_output_tokens = 1
    monkeypatch.setattr(client, "_turn", _reply)
    options = ReviewOptions(scope="xml", review_before_publish=True)
    review = FomodPipeline(llm_config=config).run(source, output, target_lang="zh_CN", options=options).review
    assert len(review.rows) == 3 and not Path(output).exists()
    assert all(r.source == "failed" and "Truncated" in r.reason for r in review.rows)


def test_installer_does_not_accept_ambiguous_result_envelopes(installer, monkeypatch):
    config, source, output = installer
    replies = iter([
        '{"results":[{"id":0,"id":0,"translation":"错"}]}',
        '{"results":[{"id":0,"translation":"错"}],"extra":true}',
    ])
    monkeypatch.setattr(client, "_turn", lambda *_: next(replies))
    options = ReviewOptions(scope="xml", review_before_publish=True)
    review = FomodPipeline(llm_config=config).run(source, output, target_lang="zh_CN", options=options).review
    assert len(review.rows) == 3 and all(r.source == "failed" and not r.translation for r in review.rows)


def test_api_selection_preserves_credentials_and_legacy_array_contract(installer, monkeypatch):
    config, source, output = installer
    config.workflow_codex_model = ""
    calls = []

    class Api:
        def chat(self, messages, max_tokens):
            assert "JSON array only" in messages[0]["content"]
            assert set(messages[-1]) == {"role", "content"}
            fields = json.loads(messages[-1]["content"])["fields"]
            calls.extend(f["original"] for f in fields)
            return json.dumps([{"id": f["id"], "translation": "译" + f["original"]} for f in fields])

    def factory(settings):
        assert settings.provider == "anthropic" and settings.model == "api-model" and settings.api_key == "private"
        assert settings.base_url == "https://api.example.invalid/v1"
        assert settings.max_concurrent == 100
        return Api()

    monkeypatch.setattr(llm_client, "create_llm_client", factory)
    options = ReviewOptions(scope="xml", review_before_publish=True)
    review = FomodPipeline(llm_config=config).run(source, output, target_lang="zh_CN", options=options).review
    assert calls == ["Options", "Armor", "Open %s"]
    assert all(r.source == "ai" for r in review.rows)


@pytest.mark.parametrize("analyze", [True, False])
def test_disabled_and_analysis_runs_never_create_a_client(tmp_path, installer, monkeypatch, analyze):
    config, source, output = installer
    monkeypatch.setattr(llm_client, "create_llm_client", lambda _: pytest.fail("unexpected model request"))
    pipeline = FomodPipeline(llm_config=config, dictionary_base_dir=tmp_path / "tm")
    result = pipeline.run(
        source, output, target_lang="zh_CN", ai_enabled=analyze, options=ReviewOptions(analyze_only=analyze)
    )
    assert all(row.source == "pending" for row in result.review.rows)
