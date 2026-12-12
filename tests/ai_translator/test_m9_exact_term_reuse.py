"""M9: direct fills keep the spelling and identity of each exact input."""

from dataclasses import replace
from unittest.mock import patch

import pytest

from tests.ai_translator import test_prepared_names as support
from tests.ai_translator.test_term_lookup_cache import adapter_for, decision
from transbridge.ai_translator.term_database import TermDatabaseManager
from transbridge.ai_translator.term_formats import TermEntry, dump_terms_csv, dump_terms_json
from transbridge.ai_translator.translator import AutoTranslator, TranslatorConfig
from transbridge.ai_translator.translator.reuse import select_translation_reuse
from transbridge.application.terminology.effective import TerminologyLookupContext
from transbridge.application.terminology.models import DecisionStatus
from transbridge.application.translation import InMemoryTranslationCheckpointPort
from transbridge.config.llm import LLMConfig


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setattr("transbridge.config.llm.get_data_dir", lambda: str(tmp_path))
    monkeypatch.setattr("transbridge.infra.llm_reasoning.with_reasoning_intent", lambda client, *_: client)
    return LLMConfig(
        term_priority=["json"],
        local_json_path=str(tmp_path / "terms.json"),
        local_csv_path=str(tmp_path / "terms.csv"),
        local_excel_path=str(tmp_path / "terms.xlsx"),
        enable_semantic_match=False,
        enable_post_process=False,
        max_concurrent=1,
    )


def _translate(config, entries):
    provider = support._Provider()
    provider.translation = "模型译文"
    translator = AutoTranslator(
        TranslatorConfig(config, "fixture.esp"),
        llm_client=provider,
        candidate_checkpoint=InMemoryTranslationCheckpointPort(),
    )
    result, collection = support._translate(translator, entries)
    assert result.failed_count == 0 and result.success_count == len(entries), result.failed_entries
    assert result.new_dynamic_terms == 0
    return provider.translation_calls, [collection.get(entry.identity).translation for entry in entries]


@pytest.mark.parametrize("source", ["json", "paratranz-json", "csv", "excel"])
def test_exact_spellings_all_commit_without_model_requests(config, source):
    term = TermEntry("Whiterun", "雪漫城", "manual", variants=["White Run"])
    if source == "excel":
        from openpyxl import Workbook

        workbook = Workbook()
        workbook.active.append(["原文", "译文", "变体"])
        workbook.active.append([term.term, term.translation, term.variants[0]])
        workbook.save(config.local_excel_path)
        workbook.close()
        config.term_priority = ["excel"]
    elif source == "csv":
        dump_terms_csv(config.local_csv_path, [term])
        config.term_priority = ["csv"]
    else:
        dump_terms_json(config.local_json_path, [term], target="canonical" if source == "json" else "paratranz")

    originals = ["Whiterun", "WHITERUN", "White Run", "  White Run  ", "ＷＨＩＴＥ\tRun", "White Run"]
    entries = [support._entry(f"row-{i}", original=text, context="BOOK:DESC") for i, text in enumerate(originals)]
    calls, translations = _translate(config, entries)

    assert calls == []
    assert translations == ["雪漫城"] * len(entries)
    assert [entry.original for entry in entries] == originals


def test_mixed_batch_only_sends_non_exact_and_case_sensitive_misses(config):
    dump_terms_json(
        config.local_json_path,
        [
            TermEntry("Whiterun", "雪漫城", "manual", variants=["White Run"]),
            TermEntry("US", "美国", "manual", case_sensitive=True, variants=["States"]),
        ],
    )
    entries = [
        support._entry("alias", original="white run", context="BOOK:DESC"),
        support._entry("partial", original="Visit White Run", context="BOOK:DESC"),
        support._entry("sensitive", original=" States ", context="BOOK:DESC"),
        support._entry("wrong-case", original="states", context="BOOK:DESC"),
    ]
    calls, translations = _translate(config, entries)

    assert calls == [("partial", "wrong-case")]
    assert translations == ["雪漫城", "模型译文", "美国", "模型译文"]


def test_colliding_spellings_keep_exact_priority_and_original_qualified_keys(config):
    dump_terms_json(
        config.local_json_path,
        [
            TermEntry("Blade", "刀", "manual", variants=["Knife"]),
            TermEntry("Sword", "剑", "manual", variants=["Blade"]),
            TermEntry("US", "美国", "manual", case_sensitive=True),
            TermEntry("us", "我们", "manual"),
        ],
    )
    originals = ["Knife", "Blade", "US", "Us"]
    manager = TermDatabaseManager(config, "fixture.esp")
    assert manager.exact_match(originals) == {"Blade": "刀", "Sword": "剑", "US": "美国", "us": "我们"}
    entries = [
        replace(support._entry("same", original=text, context="BOOK:DESC"), requires_original_match=True)
        for text in originals
    ]
    calls, translations = _translate(config, entries)

    assert calls == []
    assert translations == ["刀", "剑", "美国", "我们"]


def test_alias_must_preserve_the_input_placeholder(config):
    term = TermEntry("Gate {name}", "大门 {name}", "manual", variants=["Door {name}", "Entrance"])
    dump_terms_json(config.local_json_path, [term])
    entries = [
        support._entry("valid", original="DOOR {name}"),
        support._entry("changed", original="Door {NAME}"),
        support._entry("extra", original="Entrance"),
    ]
    selected = select_translation_reuse(entries, {}, TermDatabaseManager(config, "fixture.esp"))

    assert selected.accepted == {"valid": "大门 {name}"}
    assert selected.remaining == tuple(entries[1:])


def test_plugin_alias_overrides_and_unresolved_conflicts_are_scoped(config):
    dump_terms_json(config.local_json_path, [TermEntry("Whiterun", "旧译", "manual", variants=["White Run"])])
    adapter, _ = adapter_for(
        replace(decision("Whiterun", "项目译法"), variants=("White Run",)),
        replace(decision("Whiterun", "插件译法", plugin="a.esp"), variants=("White Run",)),
        replace(decision("Whiterun", "冲突译法", plugin="b.esp"), status=DecisionStatus.UNRESOLVED),
    )
    manager = TermDatabaseManager(
        config,
        "fixture.esp",
        effective_loader=adapter,
        terminology_context=TerminologyLookupContext("project", "variant"),
    )
    entries = [
        replace(support._entry(plugin, original="WHITE RUN"), form_id_with_plugin=f"001|{plugin}")
        for plugin in ("a.esp", "b.esp", "c.esp")
    ]
    selected = select_translation_reuse(entries, {}, manager)

    assert selected.accepted == {"a.esp": "插件译法", "c.esp": "项目译法"}
    assert selected.remaining == (entries[1],)


@pytest.mark.parametrize(
    ("status", "suppressed", "expected"),
    [
        (DecisionStatus.ADOPTED, False, "插件译法"),
        (DecisionStatus.ADOPTED, True, None),
        (DecisionStatus.UNRESOLVED, False, None),
        (DecisionStatus.REVIEW_REQUIRED, False, None),
    ],
)
def test_scoped_primary_decision_cannot_be_bypassed_by_a_later_alias(config, status, suppressed, expected):
    dump_terms_json(
        config.local_json_path,
        [
            TermEntry("White Run", "旧主词", "manual"),
            TermEntry("Whiterun", "旧别名译法", "manual", variants=["White Run", "Snow City"]),
        ],
    )
    published = decision("White Run", "插件译法", plugin="b.esp", suppressed=suppressed)
    adapter, _ = adapter_for(replace(published, status=status))
    manager = TermDatabaseManager(
        config,
        "fixture.esp",
        effective_loader=adapter,
        terminology_context=TerminologyLookupContext("project", "variant"),
    )
    manager.load_all()
    scoped = replace(support._entry("scoped", original=" WHITE RUN "), form_id_with_plugin="001|b.esp")
    other = replace(support._entry("other", original=scoped.original), form_id_with_plugin="002|a.esp")
    unrelated = replace(support._entry("unrelated", original="Snow City"), form_id_with_plugin="003|b.esp")
    context = manager.lookup_context_for_entry(scoped)
    resolved = manager.resolve_term(scoped.original, context)
    assert (resolved.translation if resolved else None) == expected

    selected = select_translation_reuse([scoped, other, unrelated], {}, manager)
    accepted = {"other": "旧别名译法", "unrelated": "旧别名译法"}
    if expected is not None:
        accepted["scoped"] = expected
    assert selected.accepted == accepted
    assert selected.remaining == ((scoped,) if expected is None else ())
    assert manager.exact_match([scoped.original], context=context) == ({"White Run": expected} if expected else {})


def test_project_decision_shadows_normalized_sensitive_alias_once_per_view(config):
    term = TermEntry("Whiterun", "旧译", "manual", case_sensitive=True, variants=["ＷＨＩＴＥ\tRUN"])
    dump_terms_json(config.local_json_path, [term])
    adapter, source = adapter_for(decision("White Run", "项目译法"))
    manager = TermDatabaseManager(
        config,
        "fixture.esp",
        effective_loader=adapter,
        terminology_context=TerminologyLookupContext("project", "variant"),
    )
    manager.load_all()
    rows = [support._entry(f"row-{i}", original=" WHITE RUN ") for i in range(100)]
    with (
        patch.object(adapter, "load", wraps=adapter.load) as load,
        patch.object(source, "snapshot", wraps=source.snapshot) as snapshot,
    ):
        for _ in range(2):
            selected = select_translation_reuse(rows, {}, manager)
            assert selected.accepted == {row.key: "项目译法" for row in rows}
        assert load.call_count == 1
        assert snapshot.call_count < len(rows)

    source.value = replace(source.value, version_id="v2", content_digest="digest2", decisions=())
    assert select_translation_reuse(rows[:1], {}, manager).accepted == {"row-0": "旧译"}
