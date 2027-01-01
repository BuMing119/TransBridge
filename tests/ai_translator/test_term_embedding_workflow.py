# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Task-bound semantic retrieval, independent of external model services."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from threading import Event, Lock
from types import SimpleNamespace

import httpx
import numpy as np
import pytest

from transbridge.ai_translator.shared_term_pool import SharedTermPool
from transbridge.ai_translator.term_database import TermDatabaseManager, TermEntry
from transbridge.ai_translator.term_embedding import TermEmbedding
from transbridge.ai_translator.term_semantic_retriever import TermSemanticRetriever
from transbridge.ai_translator.translator import AutoTranslator, TranslatorConfig
from transbridge.application.translation import InMemoryTranslationCheckpointPort
from transbridge.config.llm import EmbeddingConfig, LLMConfig
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.infra.embedding_client import LocalSentenceTransformerClient, OpenAIEmbeddingClient
from transbridge.infra.embedding_client.client import EmbeddingCancelledError


@pytest.fixture
def config(tmp_path, monkeypatch):
    def directory(stem):
        folder = tmp_path / stem
        folder.mkdir(exist_ok=True)
        return str(folder)

    monkeypatch.setattr(LLMConfig, "get_ai_translator_dir", staticmethod(directory))
    return LLMConfig(
        term_priority=["dynamic"],
        enable_semantic_match=True,
        embedding=EmbeddingConfig(mode="api", api_key="fixture", model="demo", base_url="https://test.invalid/v1"),
    )


def _terms(count):
    return [TermEntry(f"Term {i}", f"术语{i}", "test") for i in range(count)]


def test_translation_cancel_from_first_batch_releases_client_and_skips_model(config, monkeypatch, tmp_path):
    stop = Event()
    events, requests, transports = [], [], []

    def endpoint(request):
        texts = json.loads(request.content)["input"]
        requests.append(texts)
        rows = [{"index": n, "embedding": [0.6, 0.8]} for n in range(len(texts))]
        return httpx.Response(200, json={"data": rows})

    def create_http(_client):
        http = httpx.Client(transport=httpx.MockTransport(endpoint))
        transports.append(http)
        return http

    monkeypatch.setattr(OpenAIEmbeddingClient, "_create_http_client", create_http)
    monkeypatch.setattr(
        "transbridge.ai_translator.task_reference_snapshot.load_manager_references", lambda _: _terms(70)
    )

    def progress(stage, current, total, message):
        events.append((stage, current, total))
        if current == 64:
            stop.set()

    engine = AutoTranslator(
        TranslatorConfig(config, "demo.esp"),
        llm_client=object(),
        candidate_checkpoint=InMemoryTranslationCheckpointPort(),
    )
    collection = TranslationEntryCollection([TranslationEntry("one", "one", "Hello", "", 0, "BOOK:DESC")])
    result = engine.translate(collection, None, lambda *_: None, stop, stage_progress_callback=progress)
    assert result.success_count == result.failed_count == 0
    assert collection.get("one").translation == ""
    assert events == [("vector_index", 0, 0), ("vector_index", 0, 70), ("vector_index", 64, 70)]
    assert [len(batch) for batch in requests] == [64]
    assert transports[0].is_closed
    assert not list(tmp_path.rglob("*.faiss"))


class _Provider:
    available = True
    dimension = 2

    def __init__(self):
        self.batches = []
        self.closed = False

    def encode(self, texts):
        self.batches.append(texts)
        return np.tile(np.array([[0.6, 0.8]], dtype=np.float32), (len(texts), 1))

    def close(self):
        self.closed = True


def test_unwritable_cache_does_not_leave_an_open_provider_or_abort_literal_matching(config, monkeypatch):
    client = _Provider()
    monkeypatch.setattr("transbridge.infra.embedding_client.create_embedding_client", lambda _: client)

    def deny_cache(_stem):
        raise PermissionError("private cache path")

    monkeypatch.setattr(LLMConfig, "get_ai_translator_dir", staticmethod(deny_cache))
    with closing(TermSemanticRetriever(str, lambda _: _terms(1))) as retriever:
        stage, count, error = retriever.initialize(config, "one.esp", _terms(1), "legacy-global")
        assert stage == "vector_index" and count == 0
        assert "PermissionError" in error and "private cache path" not in error
        assert client.closed and not client.batches
        assert retriever.match(["example"], 3, context=None) == {}


def test_project_sources_release_shared_lock_before_encoding_and_cancel_same_cache_waiter(config, monkeypatch):
    access = Lock()
    entered, release, waiting, stop = Event(), Event(), Event(), Event()
    observed = []

    class Blocking(_Provider):
        def encode(self, texts):
            entered.set()
            assert release.wait(5)
            return super().encode(texts)

    original, queued = Blocking(), _Provider()
    clients = iter([original, queued])

    def create(_config):
        client = next(clients)
        if client is queued:
            waiting.set()
        return client

    def observe(manager):
        assert access.locked()
        observed.append(manager)

    monkeypatch.setattr("transbridge.infra.embedding_client.create_embedding_client", create)
    monkeypatch.setattr(
        "transbridge.ai_translator.task_reference_snapshot.load_manager_references", lambda _: _terms(2)
    )
    first = TermDatabaseManager(config, "source.esp")
    second = TermDatabaseManager(config, "source.esp")
    with closing(first), closing(second), ThreadPoolExecutor(max_workers=2) as pool:
        initial = pool.submit(first.load_all, access=lambda: access, observer=observe)
        try:
            assert entered.wait(3)
            assert not access.locked()
            other = pool.submit(second.load_all, access=lambda: access, observer=observe, stop_event=stop)
            assert waiting.wait(2)
            stop.set()
            other.result(timeout=2)
            assert second.get_load_log()[-1] == ("vector_index", 0, "已取消")
            assert queued.closed and not queued.batches
            assert observed == [first, second]
        finally:
            release.set()
        initial.result(timeout=3)
        assert first.get_load_log()[-1] == ("vector_index", 2, None)
    assert original.closed


def test_project_growth_encodes_only_new_rows_and_queries_once_per_scope(config, monkeypatch, tmp_path):
    pool = SharedTermPool("project", "variant", config.target_lang, path=tmp_path / "shared.json")
    pool.publish([("Sword", "剑", "auto_name", "")])
    clients = []

    def create(_):
        clients.append(_Provider())
        return clients[-1]

    def open_manager():
        return TermDatabaseManager(config, "one.esp", shared_term_pool=pool, generated_term_plugin_id="one.esp")

    monkeypatch.setattr("transbridge.infra.embedding_client.create_embedding_client", create)
    entries = [SimpleNamespace(key=str(i), original=text) for i, text in enumerate(["first", "second", "first"])]
    with closing(open_manager()) as manager:
        manager.load_all()
        result = manager.match_terms_scoped(entries)
        assert result.related_terms_by_entry == {str(i): {"Sword": "剑"} for i in range(3)}
        assert clients[0].batches == [["Sword"], ["first", "second"]]
        pool.publish([("Shield", "盾", "auto_name", "")])
        manager.match_terms_scoped(entries)
        assert clients[0].batches[-1] == ["Shield"]
    pool.publish([("Arrow", "箭", "auto_name", "")])
    with closing(open_manager()) as manager:
        manager.load_all()
        assert clients[1].batches == [["Arrow"]]


def test_cancellation_reaches_an_active_query_after_successful_build(config, monkeypatch):
    entered, interrupted, stop = Event(), Event(), Event()

    class Blocking(_Provider):
        def encode(self, texts):
            if self.batches:
                entered.set()
                assert interrupted.wait(5)
                raise RuntimeError("interrupted")
            return super().encode(texts)

        def cancel(self):
            interrupted.set()

    client = Blocking()
    monkeypatch.setattr("transbridge.infra.embedding_client.create_embedding_client", lambda _: client)
    with closing(TermSemanticRetriever(lambda _: "legacy-global", lambda _: _terms(2))) as retriever:
        assert retriever.initialize(config, "one.esp", _terms(2), "legacy-global", stop_event=stop)[1] == 2
        with ThreadPoolExecutor(max_workers=1) as pool:
            query = pool.submit(retriever.match, ["query"], 3, context=None)
            assert entered.wait(2)
            stop.set()
            assert query.result(timeout=2) == {}
            assert interrupted.is_set()
        assert not retriever.rebuild(None)
    assert client.closed


def test_local_model_stops_at_next_inference_boundary(monkeypatch):
    stop = Event()
    provider = _Provider()
    monkeypatch.setattr(LocalSentenceTransformerClient, "_load_model", lambda self: None)
    local = LocalSentenceTransformerClient()
    monkeypatch.setattr(local, "encode", provider.encode)

    def progress(stage, current, total, message):
        if current:
            stop.set()

    embedding = TermEmbedding(local, stop_event=stop, progress=progress)
    with pytest.raises(EmbeddingCancelledError):
        embedding.encode([str(i) for i in range(70)])
    assert [len(batch) for batch in provider.batches] == [32]


@pytest.mark.parametrize("cancel", [True, False])
def test_pause_between_embedding_batches_blocks_next_call_until_resume_or_cancel(monkeypatch, cancel):
    gate, paused, stop = Event(), Event(), Event()
    gate.set()
    provider = _Provider()
    monkeypatch.setattr(LocalSentenceTransformerClient, "_load_model", lambda self: None)
    local = LocalSentenceTransformerClient()
    monkeypatch.setattr(local, "encode", provider.encode)

    def progress(stage, current, total, message):
        if current == 32:
            gate.clear()
            paused.set()

    embedding = TermEmbedding(local, stop_event=stop, pause_event=gate, progress=progress)
    with ThreadPoolExecutor(max_workers=1) as pool:
        work = pool.submit(embedding.encode, [str(i) for i in range(40)])
        try:
            assert paused.wait(2)
            assert not work.done() and len(provider.batches) == 1
            if cancel:
                stop.set()
                with pytest.raises(EmbeddingCancelledError):
                    work.result(timeout=2)
                assert len(provider.batches) == 1
            else:
                gate.set()
                assert work.result(timeout=2).shape == (40, 2)
                assert [len(batch) for batch in provider.batches] == [32, 8]
        finally:
            gate.set()


def test_empty_snapshot_does_not_disable_semantic_search_in_other_scopes(config, monkeypatch):
    client = _Provider()
    monkeypatch.setattr("transbridge.infra.embedding_client.create_embedding_client", lambda _: client)
    snapshots = {"empty": [], "first": _terms(1), "second": [TermEntry("Other", "其他", "test")]}
    with closing(TermSemanticRetriever(str, snapshots.get)) as retriever:
        assert retriever.initialize(config, "scoped.esp", [], "empty") == ("vector_index", 0, None)
        assert retriever.match(["example"], 3, context="first") == {"Term 0": "术语0"}
        assert retriever.match(["example"], 3, context="empty") == {}
        assert retriever.match(["example"], 3, context="second") == {"Other": "其他"}


def test_manual_rebuild_cannot_label_older_entries_with_a_newer_revision(config, monkeypatch):
    monkeypatch.setattr("transbridge.infra.embedding_client.create_embedding_client", lambda _: _Provider())
    revisions = [_terms(1), _terms(2)]
    current = 0

    def capture(_):
        nonlocal current
        rows = revisions[current]
        current = 1
        return rows

    with closing(TermSemanticRetriever(lambda _: str(current), capture)) as retriever:
        retriever.initialize(config, "revision.esp", revisions[0], "0")
        assert retriever.rebuild(None)
        assert retriever.match(["example"], 3, context=None) == {"Term 0": "术语0", "Term 1": "术语1"}


def test_retry_does_not_keep_cancelled_load_log(config, monkeypatch):
    monkeypatch.setattr("transbridge.infra.embedding_client.create_embedding_client", lambda _: _Provider())
    stop = Event()
    stop.set()
    with closing(TermDatabaseManager(config, "retry.esp")) as manager:
        manager.load_all(stop_event=stop)
        assert manager.get_load_log()[-1] == ("vector_index", 0, "已取消")
        manager.load_all()
        assert manager.get_load_log() == [("dynamic", 0, None), ("vector_index", 0, None)]
