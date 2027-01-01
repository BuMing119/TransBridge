from dataclasses import replace

import pytest

from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.migrator.key_migrator import migrate, plan_migration
from transbridge.translation_memory.contracts import TranslationMemoryQuery
from transbridge.translation_memory.manager import QueryContext, TranslationMemoryManager
from transbridge.translation_memory.service import TranslationMemoryQueryService


def entry(original, translation="", *, key="same", flagged=True):
    return TranslationEntry(
        key, key, original, translation, 1 if translation else 0, "", requires_original_match=flagged
    )


@pytest.mark.parametrize("originals", [("First", "Second"), ("First", "First "), ("A\nB", "A\r\nB")])
def test_memory_dictionary_retains_exact_originals_and_both_apply_paths(originals):
    rows = [entry(originals[0], "T1"), entry(originals[1], "T2")]
    manager = TranslationMemoryManager()
    assert (
        manager.save_from_collection(
            TranslationEntryCollection(rows),
            mod_file_id="mod",
            source_locale="en_US",
            target_locale="zh_CN",
            source_namespace="legacy:v1",
            source_fingerprint="fingerprint",
        )
        == 2
    )
    dictionary = manager.snapshot_dictionaries()[0]
    assert len(dictionary.entries) == 2
    assert not dictionary.text_index  # Qualified records cannot pollute normalized fallback.
    targets = TranslationEntryCollection(replace(row, translation="", stage=0) for row in rows)
    before = tuple(targets)
    assert manager.apply_to_collection(targets, QueryContext("mod")).applied == 2
    assert [row.translation for row in targets] == ["T1", "T2"]
    for previous in before:
        updated = targets.get(previous.identity)
        assert updated.revision == previous.revision.next()
        assert updated.stage == previous.stage == 0
        assert previous.translation == ""
    for row in rows:
        result = TranslationMemoryQueryService(manager).query(
            TranslationMemoryQuery(row.identity, row.original, "en_US", "zh_CN", 0, "fingerprint")
        )
        assert result.selected.translation == row.translation
        assert not result.requires_confirmation


@pytest.mark.parametrize("preferred", ["mod", "other"])
def test_unqualified_dictionary_entry_cannot_fill_other_original_or_key(preferred, caplog):
    manager = TranslationMemoryManager()
    manager.add("same", "First", "T1", mod_file_id="mod")
    targets = TranslationEntryCollection([
        entry("First"),
        entry("Second"),
        entry("First "),
        entry("First", key="other"),
    ])
    result = manager.apply_to_collection(targets, QueryContext(preferred))
    assert result.applied == 1 and result.misses == 3
    assert [row.translation for row in targets] == ["T1", "", "", ""]
    assert "SOURCE_ORIGINAL_MATCH_REQUIRED" in caplog.text


def test_qualified_query_does_not_accept_normalized_or_text_fallback():
    manager = TranslationMemoryManager()
    manager.add(
        "same",
        "First",
        "T1",
        mod_file_id="mod",
        source_locale="en_US",
        target_locale="zh_CN",
        source_namespace="legacy:v1",
        source_fingerprint="fingerprint",
    )
    for row in [entry("First "), entry("First", key="other")]:
        result = TranslationMemoryQueryService(manager).query(
            TranslationMemoryQuery(row.identity, row.original, "en_US", "zh_CN", 0, "fingerprint")
        )
        assert not result.candidates and result.selected is None


def test_qualified_dictionary_records_do_not_replace_normal_dictionary_records():
    manager = TranslationMemoryManager()
    normal = entry("First", "normal", flagged=False)
    qualified = entry("First", "qualified")
    manager.save_from_collection(TranslationEntryCollection([normal, qualified]), mod_file_id="mod")
    assert manager.query(normal.key, normal.original).translation == "normal"
    assert manager.query(qualified.identity.serialize(), qualified.original).translation == "qualified"


def test_dictionary_conflict_receipt_identifies_only_the_qualified_target():
    manager = TranslationMemoryManager()
    first, second = entry("First"), entry("Second")
    for name, text in [("one", "T1"), ("two", "T2")]:
        manager.add(first.identity.serialize(), first.original, text, mod_file_id=name)
    collection = TranslationEntryCollection([first, second])
    result = manager.apply_to_collection(collection)
    assert len(result.conflicts) == 1
    assert result.conflicts[0]["entry_id"] == first.identity.serialize()
    updated = collection.get(result.conflicts[0]["entry_id"])
    assert updated.identity == first.identity and updated.revision == first.revision.next()
    assert {updated.translation, result.conflicts[0]["translation"]} == {"T1", "T2"}
    assert collection.get(second.identity) is second and not second.translation


def test_migration_matches_each_original_independently():
    old = [entry("First", "T1"), entry("Second", "T2")]
    new = [entry("First"), entry("Second")]
    planned = plan_migration(old, new, old_fingerprint="same", new_fingerprint="same")
    assert not planned.conflicts
    assert [(item.target_key.original, item.translation) for item in planned.exact] == [
        ("First", "T1"),
        ("Second", "T2"),
    ]
    targets = TranslationEntryCollection(new)
    result = migrate(TranslationEntryCollection(old), targets)
    assert result.inherited == 2
    for previous, source in zip(new, old, strict=True):
        updated = targets.get(previous.identity)
        assert (updated.translation, updated.stage) == (source.translation, 1)
        assert updated.revision == previous.revision.next()
        assert (previous.translation, previous.stage) == ("", 0)


@pytest.mark.parametrize("source_flag,target_flag", [(True, True), (True, False), (False, True)])
def test_migration_never_normalizes_when_either_side_requires_original(source_flag, target_flag, caplog):
    old = [entry("First ", "wrong", flagged=source_flag)]
    new = [entry("First", flagged=target_flag)]
    planned = plan_migration(old, new, old_fingerprint="same", new_fingerprint="same")
    assert not planned.candidates and planned.unmatched == (new[0].identity,)
    assert planned.diagnostics[0].code == "SOURCE_ORIGINAL_MATCH_REQUIRED"
    result = migrate(TranslationEntryCollection(old), TranslationEntryCollection(new))
    assert result.missed == 1 and not new[0].translation
    assert "SOURCE_ORIGINAL_MATCH_REQUIRED" in caplog.text
