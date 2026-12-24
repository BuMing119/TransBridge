from dataclasses import replace
import json
from types import SimpleNamespace

import pytest

from tests.application.translation.test_terminology_run_snapshot import _ready, _Source
from tests.conftest import make_entry, make_test_collection
from transbridge.application.assistant_agents.capabilities import QUERY_NAMES
from transbridge.application.translation.entry_alias import ai_entry_key
from transbridge.converter.plugin_entry_metadata import PLUGIN_PARENT_DIAL_FORMID
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.smart_assistant.request_scope import apply_captured_scope, capture_agent_scope
from transbridge.smart_assistant.tool_registry import ToolRegistry
from transbridge.smart_assistant.tools.entry_queries import ScopedQueries
from transbridge.smart_assistant.tools.types import ExecutionContext
from transbridge.ui.project_rows import ProjectRowsCollection


def _context(collection, selected):
    app = SimpleNamespace(
        collection=collection,
        active_slot=SimpleNamespace(collection=collection, source_id="source"),
        active_key="slot",
        active_version_identity=("project-1", "variant-1"),
        selected_entries=tuple(collection),
        filter_state={"search_all": "hidden"},
    )
    context = ExecutionContext(app_context=app)
    selection = {} if selected is None else {"selected_entry_ids": [ai_entry_key(row) for row in selected]}
    ingress = [{"message_id": "m", "selection": selection}]
    request = SimpleNamespace(source_message_ids=["m"], execution_version_json="", revision=1, work_round_id="wr")
    apply_captured_scope(request, ingress, context, workbench=True)
    return context


def _queries(context, **kwargs):
    return ScopedQueries(
        capture_agent_scope(context, **kwargs), request_id="request", revision=1, dispatch_id="dispatch", run_id="run"
    )


def test_list_then_read_long_text_ignore_live_filters_and_selection_and_never_redirect():
    entries = [*make_test_collection(200), make_entry("last", "x" * 200 + "宝剑", "译文\n  ")]
    collection = TranslationEntryCollection(entries)
    context = _context(collection, entries)
    app = context.app_context
    queries = _queries(context)
    app.selected_entries = ()
    app.collection = make_test_collection(1)
    app.active_version_identity = ("other", "variant-2")
    first = queries.execute("query_scoped_entries", {"limit": 200})
    assert first["next_offset"] == 200 and first["total"] == 201
    last = queries.execute("query_scoped_entries", {"offset": 200})
    assert last["next_offset"] is None
    assert queries.execute("query_scoped_entries", {"search_query": "宝剑"}) == {
        "total": 1,
        "entries": last["entries"],
        "next_offset": None,
    }
    key = last["entries"][0]["entry_key"]
    result = queries.execute("read_entries", {"entry_keys": [key]})
    row = result["entries"][0]
    assert row["original"].endswith("宝剑") and row["translation"] == "译文\n  "
    encoded = json.dumps(result, ensure_ascii=False)
    queries.confirm_delivery("a1", [{"role": "tool", "content": encoded[:-1]}, {"role": "user", "content": encoded}])
    assert queries.coverage()["complete"] == 0
    queries.confirm_delivery("a2", [{"role": "tool", "content": encoded}])
    assert queries.coverage()["complete"] == 1
    assert queries.evidence([row["evidence_id"]])[0]["attempt_id"] == "a2"
    assert app.filter_state == {"search_all": "hidden"} and app.selected_entries == ()
    collection.add(make_entry("new"))
    with pytest.raises(ValueError, match="失效"):
        queries.execute("query_scoped_entries", {})
    with pytest.raises(ValueError, match="失效"):
        queries.evidence([row["evidence_id"]])


def test_only_exact_authorized_identity_and_declared_arguments_are_accepted():
    a, b = [replace(make_entry("same", original), requires_original_match=True) for original in ("", "b")]
    queries = _queries(_context(TranslationEntryCollection([a, b]), [a]))
    assert set(queries.definitions) == QUERY_NAMES - {"lookup_terminology"}
    assert all(ToolRegistry.get(name) is None for name in QUERY_NAMES)
    assert queries.execute("read_entries", {"entry_keys": [a.identity.serialize()]})["entries"][0]["original"] == ""
    for key in [replace(a.identity, original=None), b.identity]:
        with pytest.raises(ValueError, match="授权"):
            queries.execute("read_entries", {"entry_keys": [key.serialize()]})
    for name, args in [
        ("query_scoped_entries", {"limit": 201}),
        ("query_scoped_entries", {"offset": True}),
        ("read_entries", {"entry_keys": [a.identity.serialize()], "source": "other"}),
        ("set_filters", {}),
        ("lookup_terminology", {"term": "Sword"}),
    ]:
        with pytest.raises(ValueError):
            queries.execute(name, args)


def test_missing_or_empty_request_selection_cannot_fall_back_to_ui_rows():
    collection = make_test_collection(5)
    assert _queries(_context(collection, [])).execute("query_scoped_entries", {})["total"] == 0
    with pytest.raises(ValueError, match="授权选区"):
        _queries(_context(collection, None)).execute("query_scoped_entries", {})


def test_legacy_in_place_mutation_invalidates_the_bound_reader():
    collection = make_test_collection(1)
    queries = _queries(_context(collection, collection))
    with pytest.warns(DeprecationWarning):
        next(iter(collection)).translation = "edited through legacy API"
    with pytest.raises(ValueError, match="失效"):
        queries.execute("query_scoped_entries", {})


def test_terminology_is_frozen_and_has_its_own_proof():
    source = _Source(_ready("old", "d1"))
    collection = make_test_collection(1)
    queries = _queries(_context(collection, collection), terminology=source)
    source.value = _ready("new", "d2", "新剑")
    assert set(queries.definitions) == QUERY_NAMES
    result = queries.execute("lookup_terminology", {"term": "Sword"})
    queries.confirm_delivery("attempt", [{"role": "tool", "content": result}])
    (proof,) = queries.evidence([result["entries"][0]["evidence_id"]])
    assert proof["translation"] == "剑" and proof["terminology_version"].endswith(":old:d1")
    assert queries.coverage()["complete"] == 0


def test_dialogue_only_follows_authorized_explicit_topic_links():
    question = make_entry("Topic:00000001|0~DIAL:FULL", "question", context="DIAL:FULL")
    answer = replace(
        make_entry("Reply:00000002|0~INFO:NAM1", "answer", context="INFO:NAM1"),
        metadata=((PLUGIN_PARENT_DIAL_FORMID, "00000001"),),
    )
    hidden = replace(answer, id="hidden", key="hidden", entry_key=None, original="private")
    collection = TranslationEntryCollection([question, answer, hidden])
    queries = _queries(_context(collection, [question, answer]))
    args = {"entry_key": question.identity.serialize()}
    result = queries.execute("read_dialogue_context", args)
    assert [row["original"] for row in result["entries"]] == ["answer"]
    assert "private" not in json.dumps(result)
    limited = _queries(_context(collection, [question]))
    missing = limited.execute("read_dialogue_context", args)
    assert missing["entries"] == [] and missing["gap"]


def test_paged_project_reads_only_the_requested_keys_and_stops_when_persisted_version_changes():
    entries = tuple(make_test_collection(201))
    token = SimpleNamespace(variant_id="variant-1", variant_revision=2)
    source = SimpleNamespace(
        preview=(), count=len(entries), info=SimpleNamespace(namespace=entries[0].identity.namespace, format_id=None)
    )
    store = SimpleNamespace(read_token=lambda variant: token)
    batches = []

    def read_entries(variant, keys, *, token):
        batches.append(keys)
        assert variant == token.variant_id == "variant-1"
        return [
            SimpleNamespace(
                snapshot=row.snapshot(),
                state=SimpleNamespace(
                    entry_key=row.identity,
                    translation=row.translation,
                    stage=SimpleNamespace(value=row.stage),
                    revision=row.revision,
                    tombstone=False,
                    external_refs=(),
                    provenance=(),
                ),
            )
            for row in entries
            if row.identity in keys
        ]

    store.read_entries = read_entries
    collection = ProjectRowsCollection(SimpleNamespace(store=store, token=token), source)
    context = _context(TranslationEntryCollection(entries), entries)
    context.app_context.collection = collection
    context.app_context.active_slot.collection = collection
    context = ExecutionContext(app_context=context.app_context)
    context.selected_entries = entries
    queries = _queries(context)
    assert not batches
    result = queries.execute("query_scoped_entries", {"offset": 200})
    assert result["total"] == 201 and batches == [(entries[200].identity,)]
    store.read_token = lambda variant: SimpleNamespace(variant_id=variant, variant_revision=3)
    with pytest.raises(ValueError, match="失效"):
        queries.execute("read_entries", {"entry_keys": [entries[0].identity.serialize()]})
    assert len(batches) == 1
