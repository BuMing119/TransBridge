# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Transactional per-file imports into a personal translation library."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest

from transbridge.converter.translation_entry import TranslationEntry
from transbridge.translation_memory.library import DictionaryLibrary, PersonalImportStats


def _entry(number, translation, *, stage=1, original="Guard"):
    form = f"{number:08X}"
    key = f"Guard:{form}|1~NPC_:FULL"
    return TranslationEntry(
        key, key, original, translation, stage, "NPC_:FULL", form_id_with_plugin=f"{form}|Guard.esp"
    )


def test_import_protects_existing_records_even_if_another_project_is_active(tmp_path):
    def reject_projection(**kwargs):
        pytest.fail("An unrelated project's terminology must not rewrite this file")

    seed = DictionaryLibrary(tmp_path)
    seed.save([_entry(1, "基准")], "Guard", main="Main", create_main=True, activate_main=True)
    seed.save([_entry(1, "现译"), _entry(2, "同译", stage=3)], "Guard")
    library = DictionaryLibrary(tmp_path, projection_factory=reject_projection)
    rows = [
        _entry(1, "旧译"),
        _entry(2, "同译", stage=3),
        _entry(3, "较早"),
        _entry(3, "最终", stage=5),
        _entry(3, "待确认", stage=2),
        _entry(4, "  "),
        _entry(5, "无原文", original=" "),
        _entry(6, "锁定", stage=9),
    ]
    assert library.save_personal_import(iter(rows), "Guard") == PersonalImportStats(
        eligible=4, inserted=1, unchanged=1, protected=1, duplicates=1
    )
    assert [r.translation for r in library.active_records()[0]] == ["现译", "同译", "最终"]
    assert library.save_personal_import(rows, "Guard", overwrite=True) == PersonalImportStats(
        eligible=4, updated=1, unchanged=2, duplicates=1
    )
    assert library.save_personal_import(rows, "Guard") == PersonalImportStats(eligible=4, unchanged=3, duplicates=1)
    personal, main, active = library.active_records()
    assert [(r.translation, r.entry_stage) for r in personal] == [("旧译", 1), ("同译", 3), ("最终", 5)]
    assert [r.translation for r in main] == ["基准"]
    assert active == "Main"


def test_import_scopes_existing_records_by_partition_source_and_original_qualifier(tmp_path):
    library = DictionaryLibrary(tmp_path)
    first = replace(_entry(1, "第一"), requires_original_match=True)
    second = replace(_entry(1, "第二", original="Sentinel"), requires_original_match=True)
    rows = [first, second]
    assert library.save_personal_import(rows, "Guard").inserted == 2
    assert library.save_personal_import(rows, "Patch").inserted == 2
    assert library.save_personal_import([replace(first, translation="旧")], "GUARD").protected == 1
    assert DictionaryLibrary(tmp_path, target_locale="de").save_personal_import(rows, "Guard").inserted == 2
    assert len(library.active_records()[0]) == 4


def test_import_empty_selection_leaves_database_absent(tmp_path):
    library = DictionaryLibrary(tmp_path)
    assert library.save_personal_import([_entry(1, "未审核", stage=2)], "Guard") == PersonalImportStats()
    assert not list(tmp_path.iterdir())


def test_import_cancellation_at_commit_rolls_back_inserts_and_updates(tmp_path, monkeypatch):
    from transbridge.translation_memory import library as storage

    library = DictionaryLibrary(tmp_path)
    library.save([_entry(1, "保留")], "Guard")
    original = storage.import_personal_records
    written = False

    def watch_writes(*args, **kwargs):
        nonlocal written
        result = original(*args, **kwargs)
        assert result.inserted == result.updated == 1
        written = True
        return result

    def checkpoint():
        if written:
            raise RuntimeError("cancelled")

    monkeypatch.setattr(storage, "import_personal_records", watch_writes)
    with pytest.raises(RuntimeError, match="cancelled"):
        library.save_personal_import(
            [_entry(1, "覆盖"), _entry(2, "新增")], "Guard", overwrite=True, checkpoint=checkpoint
        )
    assert list(library.browse()) == [("Guard", "保留", "Guard")]


def test_concurrent_imports_protect_first_commit_and_report_accurate_counts(tmp_path):
    ready = Barrier(2, timeout=5)

    def run(translation):
        library = DictionaryLibrary(tmp_path)
        ready.wait()
        return library.save_personal_import([_entry(1, translation)], "Guard")

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, ["甲", "乙"]))
    assert sorted((r.inserted, r.protected) for r in results) == [(0, 1), (1, 0)]
    assert list(DictionaryLibrary(tmp_path).browse()) == [("Guard", "甲" if results[0].inserted else "乙", "Guard")]
