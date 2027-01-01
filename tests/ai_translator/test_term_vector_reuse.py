"""Persistence, scope changes and interrupted updates of terminology vectors."""

import json
from pathlib import Path
from threading import Event
from unittest.mock import patch

import numpy as np
import pytest

from tests.ai_translator.test_term_vector_index import _FakeEmbeddingClient, _make_terms
from transbridge.ai_translator.term_database import TermEntry
from transbridge.ai_translator.term_vector_index import TermVectorIndex
from transbridge.ai_translator.term_vector_manifest import embedding_fingerprint
from transbridge.config.llm import LLMConfig
from transbridge.infra.embedding_client.client import EmbeddingCancelledError


@pytest.fixture
def create(tmp_path, monkeypatch):
    monkeypatch.setattr(LLMConfig, "get_ai_translator_dir", staticmethod(lambda _stem: str(tmp_path)))

    def factory(client=None, *, source="Demo.esp"):
        return TermVectorIndex(source, client or _FakeEmbeddingClient(), similarity_threshold=0)

    return factory


def test_fresh_manager_encodes_only_new_shared_terms(create):
    class Client(_FakeEmbeddingClient):
        def encode(self, texts):
            self.encode_calls.append(list(texts))
            return np.ones((len(texts), self.dimension), dtype="float32")

    scope = "project:variant:version:content:project:shared:('project', 'variant', 'zh_CN'):None"
    terms = [TermEntry(f"Term {n}", f"术语{n}", "test") for n in range(5954)]
    assert create(Client()).build_index(terms[:5939], snapshot_identity=f"{scope}:1")
    client = Client()
    assert create(client).build_index(terms, snapshot_identity=f"{scope}:16")
    assert client.encode_calls == [[entry.term for entry in terms[5939:]]]
    cached = Client()
    assert create(cached).build_index(terms, snapshot_identity=f"{scope}:16")
    assert cached.encode_calls == []


@pytest.mark.parametrize("change", ["plugin", "project", "model", "file", "dimension", "force"])
def test_partial_reuse_requires_the_same_scope_and_model(create, change):
    scope = "project:variant:version:content:project:shared:pool:None:1"
    original = create(source="first/Demo.esp")
    assert original.build_index(_make_terms(), snapshot_identity=scope)
    data = Path(original._meta_path).read_text(encoding="utf-8")
    assert "first" not in data and "project:variant" not in data
    if change == "plugin":
        scope = scope.replace("None", "plugin")
    elif change == "project":
        scope = scope.replace("project:variant", "other:variant")
    client = _FakeEmbeddingClient(
        dim=4 if change == "dimension" else 8, identity="new" if change == "model" else "fake-v1"
    )
    index = create(client, source="second/Demo.esp" if change == "file" else "first/Demo.esp")
    terms = [*_make_terms(), TermEntry("Castle", "城堡", "test")]
    assert index.build_index(terms, snapshot_identity=scope, force=change == "force")
    assert client.encode_calls == [["Dragon", "Dragons", "Whiterun", "Jarl", "Castle"]]


def test_legacy_v2_requires_exact_match_before_incremental_use(create):
    original = create()
    assert original.build_index(_make_terms())
    path = Path(original._meta_path)
    metadata = json.loads(path.read_text(encoding="utf-8"))
    metadata.pop("source_bound")
    metadata["embedding_fingerprint"] = embedding_fingerprint(_FakeEmbeddingClient())
    path.write_text(json.dumps(metadata), encoding="utf-8")
    exact = _FakeEmbeddingClient()
    assert create(exact).build_index(_make_terms())
    assert exact.encode_calls == []
    changed = _FakeEmbeddingClient()
    assert create(changed).build_index([*_make_terms(), TermEntry("Castle", "城堡", "test")])
    assert changed.encode_calls == [["Dragon", "Dragons", "Whiterun", "Jarl", "Castle"]]


def test_unscoped_storage_api_requires_a_complete_snapshot(tmp_path):
    import faiss

    from transbridge.ai_translator.term_vector_storage import load_index, save_index

    index = faiss.IndexFlatIP(8)
    index.add(np.ones((1, 8), dtype="float32"))
    paths = str(tmp_path / "cache.faiss"), str(tmp_path / "cache.json")
    client = _FakeEmbeddingClient()
    rows = [{"text": "Dragon", "term": "Dragon", "translation": "龙"}]
    save_index(*paths, faiss=faiss, client=client, term_hash="first", rows=rows, index=index)
    entries = [("Dragon", "Dragon", "龙")]
    loaded, actual, active, inactive = load_index(
        *paths, faiss=faiss, client=client, term_hash="first", entries=entries
    )
    assert loaded.ntotal == 1 and actual == rows and active == {"Dragon": 0} and not inactive
    assert load_index(*paths, faiss=faiss, client=client, term_hash="other", entries=entries) is None


def test_custom_model_dimension_change_refreshes_only_incompatible_rows(create):
    class Dynamic(_FakeEmbeddingClient):
        @property
        def dimension(self):
            return self._dim if self.encode_calls else 0

        @property
        def index_identity(self):
            return {"model": "dynamic"}

    terms = [*_make_terms(), TermEntry("Castle", "城堡", "test")]
    assert create(Dynamic(2)).build_index(terms[:-1])
    client = Dynamic(3)
    assert create(client).build_index(terms)
    assert client.encode_calls == [["Castle"], ["Dragon", "Dragons", "Whiterun", "Jarl"]]
    cached = Dynamic(3)
    index = create(cached)
    assert index.build_index(terms)
    assert cached.encode_calls == [] and index._index.d == 3


@pytest.mark.parametrize("damage", ["bad_dimension", "missing_row", "invalid_row"])
def test_corrupt_rows_cannot_seed_an_incremental_update(create, damage):
    index = create()
    assert index.build_index(_make_terms())
    path = Path(index._meta_path)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if damage == "bad_dimension":
        manifest["dimension"] = 8.5
    elif damage == "missing_row":
        manifest["terms"].pop()
    else:
        manifest["terms"][0]["translation"] = None
    path.write_text(json.dumps(manifest), encoding="utf-8")
    client = _FakeEmbeddingClient()
    assert create(client).build_index([*_make_terms(), TermEntry("Castle", "城堡", "test")])
    assert client.encode_calls == [["Dragon", "Dragons", "Whiterun", "Jarl", "Castle"]]


def test_reopened_index_drops_old_forms_and_compacts_without_reencoding_survivors(create):
    assert create().build_index(_make_terms())
    updated = _make_terms()[:2]
    updated[1].translation = "雪漫城"
    client = _FakeEmbeddingClient()
    index = create(client)
    assert index.build_index(updated)
    assert client.encode_calls == [["Whiterun"]]
    assert index._index.ntotal == 3
    reopened = create()
    assert reopened.build_index(updated)
    results = reopened.search_hybrid("Whiterun", top_k=10)
    assert {(hit.term, hit.translation) for hit in results} == {("Dragon", "龙"), ("Whiterun", "雪漫城")}


@pytest.mark.parametrize("when", ["bm25", "staging"])
@pytest.mark.parametrize("existing", [False, True])
def test_cancel_before_publication_leaves_disk_and_previous_rows_untouched(create, tmp_path, existing, when):
    client = _FakeEmbeddingClient()
    index = create(client)
    terms = _make_terms()
    if existing:
        assert index.build_index(terms)
    before = {path: path.read_bytes() for path in tmp_path.iterdir()}
    stop = Event()
    changed = [*terms, TermEntry("Castle", "城堡", "test")]
    if when == "bm25":
        hook = patch.object(index, "_build_bm25", side_effect=lambda _rows: stop.set())
    else:
        import faiss

        write = faiss.write_index

        def cancel_after_write(*args):
            write(*args)
            stop.set()

        hook = patch.object(faiss, "write_index", side_effect=cancel_after_write)
    with hook:
        assert not index.build_index(changed, stop_event=stop)
    assert stop.is_set() and not index.available and "cancelled" in index.init_error
    assert {path: path.read_bytes() for path in tmp_path.iterdir()} == before
    assert "Castle" not in index._row_map
    assert index.build_index(changed)
    assert index.init_error is None and index._index.ntotal == 5
    assert client.encode_calls[-1] == (["Castle"] if existing else ["Dragon", "Dragons", "Whiterun", "Jarl", "Castle"])


def test_failed_manifest_publication_restores_previous_cache(create, tmp_path, monkeypatch):
    index = create()
    assert index.build_index(_make_terms())
    before = {path: path.read_bytes() for path in tmp_path.iterdir()}
    replace = Path.replace

    def fail_manifest_once(path, destination):
        if path.name == "terms.json":
            raise OSError("test interrupted publication")
        return replace(path, destination)

    monkeypatch.setattr(Path, "replace", fail_manifest_once)
    assert not index.build_index([*_make_terms(), TermEntry("Castle", "城堡", "test")])
    assert {path: path.read_bytes() for path in tmp_path.iterdir()} == before
    client = _FakeEmbeddingClient()
    assert create(client).build_index(_make_terms())
    assert client.encode_calls == []


def test_failed_increment_does_not_repeat_the_request_or_log_unsanitized_errors(create, caplog):
    index = create()
    assert index.build_index(_make_terms())
    terms = [*_make_terms(), TermEntry("Castle", "城堡", "test")]
    with patch.object(index._embedding_client, "encode", side_effect=RuntimeError("secret example")) as encode:
        assert not index.build_index(terms)
        encode.assert_called_once_with(["Castle"])
    assert "secret example" not in index.init_error + caplog.text
    assert index.build_index(_make_terms())
    assert "Castle" not in {hit.term for hit in index.search("Castle")}


@pytest.mark.parametrize("hybrid", [True, False])
def test_query_batch_encodes_only_unique_nonblank_cache_misses(create, hybrid):
    client = _FakeEmbeddingClient()
    index = create(client)
    assert index.build_index(_make_terms())
    search = index.search_hybrid_batch if hybrid else index.search_batch
    queries = ["Dragon", " ", "Dragon", "", "Jarl"]
    result = search(queries)
    assert result["Dragon"] and result["Jarl"]
    assert result[" "] == result[""] == []
    assert client.encode_calls[1:] == [["Dragon", "Jarl"]]
    assert search(queries) == result
    assert len(client.encode_calls) == 2


def test_cancelled_hybrid_query_returns_no_fallback_or_error(create, caplog):
    index = create()
    assert index.build_index(_make_terms())
    with patch.object(index._embedding_client, "encode", side_effect=EmbeddingCancelledError()) as encode:
        assert not index.search_hybrid("Dragon")
        encode.assert_called_once()
    assert not [record for record in caplog.records if record.levelname in {"WARNING", "ERROR"}]
