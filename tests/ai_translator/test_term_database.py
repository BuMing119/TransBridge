"""逐条术语作用域测试（Story 16）。"""

from __future__ import annotations

import json
from threading import Lock
from types import SimpleNamespace

import pytest

from transbridge.ai_translator.prompt_builder import PromptBuilder
from transbridge.ai_translator.term_database import TermDatabaseManager, TermEntry
from transbridge.ai_translator.term_semantic_retriever import TermSemanticRetriever
from transbridge.ai_translator.translator.request import translation_request


def _entry(key: str, original: str):
    return SimpleNamespace(key=key, original=original)


def _manager(terms: list[TermEntry], vector_index=None) -> TermDatabaseManager:
    manager = object.__new__(TermDatabaseManager)
    manager._retrieval_enabled = True
    manager._effective_terms = lambda: terms
    manager._semantic_index = TermSemanticRetriever(
        manager._snapshot_identity, manager._effective_terms, index=vector_index
    )
    return manager


def _term(
    term: str,
    translation: str,
    *,
    case_sensitive: bool = False,
    variants: list[str] | None = None,
) -> TermEntry:
    return TermEntry(
        term=term,
        translation=translation,
        source="fixture",
        case_sensitive=case_sensitive,
        variants=variants or [],
    )


def test_resolve_term_returns_effective_entry_case_insensitively():
    expected = _term("Riverwood", "溪木镇")
    manager = _manager([expected])

    assert manager.resolve_term(" riverWOOD ") is expected
    assert manager.has_term("RIVERWOOD") is True
    assert manager.resolve_term("Unknown") is None


def test_resolve_term_does_not_treat_variant_as_primary_conflict():
    manager = _manager([_term("Whiterun", "白漫城", variants=["White Run"])])

    assert manager.resolve_term("White Run") is None


def test_resolve_term_uses_nfkc_whitespace_casefold_and_last_effective_entry_wins():
    lower_priority = TermEntry(
        term="Ｒｉｖｅｒ\u3000 Wood",
        translation="低优先译法",
        source="json",
        context="global-low",
    )
    authoritative = TermEntry(
        term="river wood",
        translation="高优先译法",
        source="dynamic",
        context="project-high",
    )
    manager = _manager([lower_priority, authoritative])

    resolved = manager.resolve_term("  RIVER\t\nWOOD  ")

    assert resolved is authoritative
    assert resolved.source == "dynamic"
    assert resolved.context == "project-high"
    assert manager.exact_match(["  RIVER\t\nWOOD  "]) == {"river wood": "高优先译法"}


def test_resolve_term_last_wins_for_case_variants_without_using_variants():
    earlier = _term("DragonBorn", "旧译", variants=["Last Dovahkiin"])
    later = _term("dragonborn", "龙裔", variants=["The Dragonborn"])
    manager = _manager([earlier, later])

    assert manager.resolve_term("DRAGONBORN") is later
    assert manager.resolve_term("The Dragonborn") is None
    assert manager.exact_match(["DRAGONBORN"]) == {"dragonborn": "龙裔"}


def test_resolve_term_last_wins_follows_configured_source_priority(monkeypatch):
    lower_priority = TermEntry("Ｒｉｖｅｒｗｏｏｄ", "低优先译法", "json")
    authoritative = TermEntry("riverwood", "项目译法", "dynamic")
    manager = object.__new__(TermDatabaseManager)
    manager._config = SimpleNamespace(term_priority=["dynamic", "json"])
    manager._load_log = []
    monkeypatch.setattr(manager, "_load_json", lambda: [lower_priority])
    monkeypatch.setattr(manager, "_load_dynamic", lambda: [authoritative])
    monkeypatch.setattr(manager, "_save_source_cache", lambda *_args: None)
    monkeypatch.setattr(manager, "save_merged_cache", lambda *_args: None)

    effective = manager._load_all_with_metadata()
    monkeypatch.setattr(manager, "_effective_terms", lambda: effective)

    assert effective == [lower_priority, authoritative]
    assert manager.resolve_term("RIVERWOOD") is authoritative
    assert manager.exact_match(["RIVERWOOD"]) == {"riverwood": "项目译法"}


def test_scoped_matches_preserve_flat_compatibility_and_explicit_ownership():
    manager = _manager([
        _term("Dragonborn", "龙裔"),
        _term("The Bannered Mare", "母马横幅旅店"),
        _term("Black Briar Lodge", "黑棘据点"),
        _term("Whiterun", "白漫城", variants=["White Run"]),
    ])
    entries = [
        _entry("a", "Speak to the Dragonborn."),
        _entry("b", "Visit Bannered Mare."),
        _entry("c", "Black Briar"),
        _entry("d", "White Run is nearby."),
        _entry("e", "Nothing relevant."),
    ]

    scoped = manager.match_terms_scoped(entries, enable_semantic=False)

    assert manager.match_terms_enhanced(entries, enable_semantic=False) == scoped.flat_terms
    assert scoped.terms_by_entry == {
        "a": {"Dragonborn": "龙裔"},
        "b": {"The Bannered Mare": "母马横幅旅店"},
        "c": {"Black Briar Lodge": "黑棘据点"},
        "d": {"Whiterun": "白漫城"},
        "e": {},
    }


def test_case_sensitive_term_only_binds_matching_case():
    manager = _manager([_term("Dovah", "龙语", case_sensitive=True)])
    entries = [_entry("upper", "Dovah speaks"), _entry("lower", "dovah speaks")]

    scoped = manager.match_terms_scoped(entries, enable_semantic=False)

    assert scoped.terms_by_entry["upper"] == {"Dovah": "龙语"}
    assert scoped.terms_by_entry["lower"] == {}


def test_reverse_recall_preserves_literal_boundaries_order_and_entry_ownership():
    manager = _manager([
        _term("Red Rock", "红岩"),
        _term("Rock", "岩石", case_sensitive=True),
        _term("Rock Camp", "岩石营地", case_sensitive=True),
        _term("Dawnstar", "晨星城", variants=["Dawn Star"]),
        _term("Sky Temple", "天空神殿"),
        _term("Rockfall", "落石"),
        _term("Bedrock", "基岩"),
        _term("Rock\tMine", "矿场"),
        _term("First-Dawn", "破晓"),
        _term("Old Rock Hall", "旧岩厅"),
    ])
    entries = [_entry("prefix", "DAWN"), _entry("both", "rock"), _entry("short", "Sky")]

    scoped = manager.match_terms_scoped(entries, enable_semantic=False)

    rock_terms = [("Red Rock", "红岩"), ("Rock", "岩石"), ("Rock Camp", "岩石营地")]
    assert list(scoped.flat_terms.items()) == [*rock_terms, ("Dawnstar", "晨星城")]
    assert list(scoped.terms_by_entry["both"].items()) == rock_terms
    assert scoped.terms_by_entry["prefix"] == {"Dawnstar": "晨星城"}
    assert scoped.terms_by_entry["short"] == {}


def test_in_flight_terms_keep_flat_compatibility_but_only_bind_related_entry():
    manager = _manager([])
    entries = [_entry("related", "Ask New Hero for help."), _entry("other", "Good morning.")]

    scoped = manager.match_terms_scoped(
        entries,
        enable_semantic=False,
        in_flight_terms={"New Hero": "新英雄", "Unused Name": "未使用名称"},
    )

    assert scoped.flat_terms == {"New Hero": "新英雄", "Unused Name": "未使用名称"}
    assert scoped.terms_by_entry == {
        "related": {"New Hero": "新英雄"},
        "other": {},
    }


def test_semantic_top_three_results_preserve_query_ownership_and_duplicate_originals():
    calls = []

    class VectorIndex:
        available = True

        def search_hybrid_batch(self, originals, top_k):
            calls.append((list(originals), top_k))
            return {
                "first query": [
                    SimpleNamespace(term="A", translation="甲"),
                    SimpleNamespace(term="B", translation="乙"),
                    SimpleNamespace(term="C", translation="丙"),
                ],
                "second query": [
                    SimpleNamespace(term="B", translation="乙"),
                    SimpleNamespace(term="D", translation="丁"),
                ],
            }

    manager = _manager([], VectorIndex())
    entries = [
        _entry("first-1", "first query"),
        _entry("first-2", "first query"),
        _entry("second", "second query"),
    ]

    scoped = manager.match_terms_scoped(entries, enable_semantic=True)

    assert calls == [(["first query", "first query", "second query"], 3)]
    assert scoped.flat_terms == {"A": "甲", "B": "乙", "C": "丙", "D": "丁"}
    assert scoped.terms_by_entry == {"first-1": {}, "first-2": {}, "second": {}}
    assert scoped.related_terms_by_entry == {
        "first-1": {"A": "甲", "B": "乙", "C": "丙"},
        "first-2": {"A": "甲", "B": "乙", "C": "丙"},
        "second": {"B": "乙", "D": "丁"},
    }


def test_batch_limit_uses_existing_priority_and_filters_entry_bindings():
    manager = _manager([_term("Exact", "精确"), _term("Longer Forward", "正向")])
    entries = [_entry("exact", "Exact"), _entry("forward", "Use Longer Forward now")]

    scoped = manager.match_terms_scoped(entries, enable_semantic=False, max_terms=1)

    assert scoped.flat_terms == {"Exact": "精确"}
    assert scoped.terms_by_entry == {
        "exact": {"Exact": "精确"},
        "forward": {},
    }


@pytest.mark.parametrize("contextual", [False, True])
def test_request_separates_ranked_candidates_after_fresh_terms_arrive(contextual):
    entries = [_entry("a", "Ask the Hero."), _entry("b", "Ask the stranger."), _entry("c", "Farewell.")]
    candidates = {"hero": "候选英雄", "Whiterun": "雪漫", "Riften": "裂谷", "Solitude": "独孤"}

    def search(originals, *, top_k):
        assert top_k == 3
        return {
            text: [SimpleNamespace(term=k, translation=v) for k, v in candidates.items()][:top_k]
            for text in originals
            if text != "Farewell."
        }

    manager = _manager([], SimpleNamespace(available=True, search_hybrid_batch=search, search_batch=search))
    manager.uses_project_context = lambda: contextual
    manager.lookup_context_for_entry = lambda _entry: None
    manager._snapshot_identity = lambda _context: "legacy-global"
    shared_terms = {}
    events = []
    request = translation_request(
        manager=manager,
        builder=PromptBuilder(),
        entries=entries,
        batch_type="对话",
        config=SimpleNamespace(),
        shared_terms=shared_terms,
        terms_lock=Lock(),
        required_terms={},
        effective_required={},
        log=lambda _: None,
        prepared=lambda: events.append("prepared"),
        stream=lambda _: events.append("stream"),
    )
    matches = request.prepare()
    assert events == []
    shared_terms["Hero"] = "英雄"
    messages = request.finalize(matches)
    assert events[:2] == ["prepared", "stream"]
    payload = json.loads(messages[-1]["content"].split("<translation_entries>")[1].split("</translation_entries>")[0])

    assert "related_terms" in messages[0]["content"]
    assert payload == {
        "a": {
            "source": entries[0].original,
            "terms": {"Hero": "英雄"},
            "related_terms": {"Whiterun": "雪漫", "Riften": "裂谷"},
        },
        "b": {
            "source": entries[1].original,
            "related_terms": {"hero": "候选英雄", "Whiterun": "雪漫", "Riften": "裂谷"},
        },
        "c": {"source": entries[2].original},
    }
    assert list(payload["b"]["related_terms"]) == ["hero", "Whiterun", "Riften"]


def test_empty_entries_and_non_positive_limit_return_empty_scopes():
    manager = _manager([_term("A", "甲")])

    assert manager.match_terms_scoped([], enable_semantic=True).flat_terms == {}
    scoped = manager.match_terms_scoped([_entry("a", "A")], max_terms=0)
    assert scoped.flat_terms == {}
    assert scoped.terms_by_entry == {"a": {}}


def test_disabled_retrieval_returns_source_only_scope_without_scanning_terms():
    manager = _manager([_term("A", "甲")])
    manager._retrieval_enabled = False
    manager._effective_terms = lambda: (_ for _ in ()).throw(AssertionError("must not scan"))

    scoped = manager.match_terms_scoped([_entry("a", "A")])

    assert scoped.flat_terms == {}
    assert scoped.terms_by_entry == {"a": {}}


def test_load_all_forwards_stop_event_to_semantic_index_initialize(monkeypatch):
    import threading

    from transbridge.ai_translator.term_lookup_cache import TermLookupCache

    manager = object.__new__(TermDatabaseManager)
    manager._retrieval_enabled = True
    manager._config = SimpleNamespace(
        enable_semantic_match=True,
        embedding=SimpleNamespace(mode="api"),
    )
    manager._esp_path = "Mod.esp"
    manager._shared_term_pool = None
    manager._load_log = []
    manager._load_completed = False
    manager._lookup_cache = TermLookupCache()
    manager._effective_loader = None
    manager._terminology_context = None
    captured = {}

    def fake_initialize(config, esp_path, entries, identity, *, stop_event=None, pause_event=None, progress=None):
        captured["stop_event"] = stop_event
        return ("vector_index", 0, "已取消")

    manager._semantic_index = SimpleNamespace(initialize=fake_initialize)
    monkeypatch.setattr(
        "transbridge.ai_translator.task_reference_snapshot.load_manager_references",
        lambda _mgr: [_term("Dragon", "龙")],
    )
    stop_event = threading.Event()
    stop_event.set()

    manager.load_all(stop_event=stop_event)

    assert captured["stop_event"] is stop_event
