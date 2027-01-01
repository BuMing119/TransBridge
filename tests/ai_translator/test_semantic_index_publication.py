from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest

from transbridge.ai_translator.term_database import TermDatabaseManager
from transbridge.config.llm import EmbeddingConfig, LLMConfig


@pytest.mark.parametrize("rebuild", [False, True], ids=["initial-semantic", "rebuild-hybrid"])
def test_query_never_reads_an_index_during_build(tmp_path, monkeypatch, rebuild):
    building = Event()
    release = Event()
    read = Event()
    query_started = Event()

    class Index:
        available = True

        def __init__(self, *_args, **_kwargs):
            self.translation = ""

        def build_index(self, _entries, *, force=False, snapshot_identity=None, stop_event=None):
            if force == rebuild:
                self.translation = "构建中"
                building.set()
                assert release.wait(5)
            self.translation = "已发布"
            return True

        def search_batch(self, texts, **_kwargs):
            translation = self.translation
            read.set()
            return {text: (SimpleNamespace(term="Related", translation=translation),) for text in texts}

        search_hybrid_batch = search_batch

    monkeypatch.setattr(LLMConfig, "get_ai_translator_dir", staticmethod(lambda _stem: str(tmp_path)))
    monkeypatch.setattr(
        "transbridge.infra.embedding_client.create_embedding_client", lambda _: SimpleNamespace(available=True)
    )
    monkeypatch.setattr("transbridge.ai_translator.term_vector_index.TermVectorIndex", Index)
    config = LLMConfig(term_priority=["dynamic"], enable_semantic_match=True, embedding=EmbeddingConfig(mode="api"))
    manager = TermDatabaseManager(config, "source.esp")
    if rebuild:
        manager.load_all()

    def run_query():
        query_started.set()
        if rebuild:
            return manager.match_terms_scoped([SimpleNamespace(key="entry", original="question")])
        return manager.semantic_match(["question"])

    with ThreadPoolExecutor(max_workers=2) as workers:
        build = workers.submit(manager.rebuild_vector_index if rebuild else manager.load_all)
        try:
            assert building.wait(5)
            query = workers.submit(run_query)
            assert query_started.wait(5)
            read.wait(0.25)
        finally:
            release.set()
        build.result(timeout=5)
        result = query.result(timeout=5)
    actual = result.related_terms_by_entry["entry"] if rebuild else result
    assert actual == {"Related": "已发布"}
