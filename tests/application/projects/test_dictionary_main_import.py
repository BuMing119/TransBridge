from __future__ import annotations

import json
import threading

import pytest

from tests.contracts.io.test_translation_import_policy import target_and_source
from tests.plugin_fixtures import write_plugin
from transbridge.application.contracts import RequestContext
from transbridge.application.projects import dictionary_main_import
from transbridge.application.projects.dictionary_main_import import (
    MainLibraryImportRequest,
    import_main_library_from_file,
)
from transbridge.parser.plugin_parser import PluginParser
from transbridge.translation_memory.library import DictionaryLibrary, MainLibrarySummary


def test_import_bilingual_xml_creates_appends_and_activates_main_library(tmp_path):
    _target, xml_path = target_and_source(tmp_path, "xml.eet")
    extra_json = tmp_path / "extra.json"
    extra_json.write_text(
        json.dumps([{"key": "extra_k", "original": "Shield", "translation": "盾牌", "stage": 1}]),
        encoding="utf-8",
    )
    db_dir = tmp_path / "db"
    ctx = RequestContext("test")

    created = import_main_library_from_file(
        MainLibraryImportRequest(
            source_path=str(xml_path),
            main_name="大学汉化",
            create_new=True,
            base_dir=db_dir,
            activate=True,
        ),
        ctx,
    )
    assert created.main_name == "大学汉化"
    assert created.imported_count == 1
    assert created.eligible_entries == 1
    assert created.activated

    appended = import_main_library_from_file(
        MainLibraryImportRequest(
            source_path=str(extra_json),
            main_name="大学汉化",
            create_new=False,
            base_dir=db_dir,
            format_hint="json.paratranz",
        ),
        ctx,
    )
    assert appended.imported_count == 1
    lib = DictionaryLibrary(db_dir)
    assert lib.active_main() == "大学汉化"
    assert lib.list_main_summaries() == [MainLibrarySummary("大学汉化", 2, True)]


def test_import_rejects_standalone_plugin_without_paired_translation(tmp_path):
    plugin = write_plugin(tmp_path / "Follower.esp", [(0x800, "Greeting", "Hello")])
    db_dir = tmp_path / "db"
    with pytest.raises(ValueError, match="单个插件文件仅包含原文"):
        import_main_library_from_file(
            MainLibraryImportRequest(
                source_path=str(plugin), main_name="FollowerLib", create_new=True, base_dir=db_dir
            ),
            RequestContext("test"),
        )
    assert DictionaryLibrary(db_dir).list_mains() == []


def test_import_paired_plugin_and_translated_plugin_populates_exact_records(tmp_path):
    (tmp_path / "orig").mkdir()
    (tmp_path / "cn").mkdir()
    original_esp = write_plugin(tmp_path / "orig" / "Quest.esp", [(0x800, "Sword", "Iron Sword")])
    translated_esp = write_plugin(tmp_path / "cn" / "Quest.esp", [(0x800, "Sword", "铁剑")])
    db_dir = tmp_path / "db"

    result = import_main_library_from_file(
        MainLibraryImportRequest(
            source_path=str(original_esp),
            translation_path=str(translated_esp),
            main_name="QuestLib",
            create_new=True,
            base_dir=db_dir,
            activate=True,
        ),
        RequestContext("test"),
    )
    assert result.imported_count == 1
    lib = DictionaryLibrary(db_dir)
    entries = list(lib.library_entries(library_name="QuestLib"))
    assert entries == [("Iron Sword", "铁剑", "QuestLib", "Quest")]


def test_paired_json_only_writes_matching_originals_and_eligible_source_stages(tmp_path, caplog):
    stages = (1, 0, 2, 1, 3, 5)
    plugin = write_plugin(tmp_path / "Quest.esp", [(0x800 + i, f"Key{i}", f"Text{i}") for i in range(len(stages))])
    entries = PluginParser().parse_plugin(plugin)
    records = [
        {"key": entry.key, "original": entry.original, "translation": f"译文{i}", "stage": stage}
        for i, (entry, stage) in enumerate(zip(entries, stages, strict=True))
    ]
    records[0]["original"] = "Outdated"
    pair = tmp_path / "pair.json"
    pair.write_text(json.dumps(records), encoding="utf-8")
    request = MainLibraryImportRequest(
        source_path=str(plugin),
        translation_path=str(pair),
        main_name="Quest",
        create_new=True,
        base_dir=tmp_path,
        activate=True,
    )
    result = import_main_library_from_file(request, RequestContext("test"))
    assert result.imported_count == result.eligible_entries == 3
    assert not result.note
    assert "SOURCE_ORIGINAL_MATCH_REQUIRED" not in caplog.text
    saved = DictionaryLibrary(tmp_path).active_records()[1]
    assert {(row.original, row.translation, row.entry_stage) for row in saved} == {
        ("Text3", "译文3", 1),
        ("Text4", "译文4", 3),
        ("Text5", "译文5", 5),
    }


def test_paired_paratranz_id_cannot_redirect_a_translation_to_another_key(tmp_path):
    primary = tmp_path / "source.json"
    primary.write_text(
        json.dumps([
            {"key": "K1", "id": 1, "original": "New"},
            {"key": "K2", "id": 2, "original": "Old"},
            {"key": "K3", "id": 3, "original": "New"},
        ]),
        encoding="utf-8",
    )
    pair = tmp_path / "pair.json"
    pair.write_text(
        json.dumps([
            {"key": "K1", "id": 2, "original": "Old", "translation": "过期译文", "stage": 1},
            {"key": "K3", "id": 1, "original": "New", "translation": "有效译文", "stage": 3},
        ]),
        encoding="utf-8",
    )
    request = MainLibraryImportRequest(
        source_path=str(primary), translation_path=str(pair), main_name="Quest", create_new=True, base_dir=tmp_path
    )

    result = import_main_library_from_file(request, RequestContext("test"))

    assert result.imported_count == result.eligible_entries == 1
    assert list(DictionaryLibrary(tmp_path).library_entries(library_name="Quest")) == [
        ("New", "有效译文", "Quest", "source")
    ]


@pytest.mark.parametrize(("original", "stage"), [("Old", 1), ("Hello", 0)])
def test_rejected_pair_does_not_create_empty_main(tmp_path, original, stage):
    plugin = write_plugin(tmp_path / "Hello.esp", [(0x800, "Greeting", "Hello")])
    entry = PluginParser().parse_plugin(plugin)[0]
    pair = tmp_path / "pair.json"
    pair.write_text(json.dumps([{"key": entry.key, "original": original, "translation": "你好", "stage": stage}]))
    request = MainLibraryImportRequest(
        source_path=str(plugin), translation_path=str(pair), main_name="Empty", create_new=True, base_dir=tmp_path
    )
    with pytest.raises(ValueError, match="不包含可入库"):
        import_main_library_from_file(request, RequestContext("test"))
    assert DictionaryLibrary(tmp_path).list_mains() == []


def test_paired_dsd_checks_original_only_when_provided(tmp_path):
    plugin = write_plugin(tmp_path / "Test.esp", [(0x800, "First", "Hello"), (0x801, "Second", "World")])
    pair = tmp_path / "pair.json"
    pair.write_text(
        json.dumps([
            {"form_id": "800|Test.esp", "type": "NPC_ FULL", "string": "你好"},
            {"form_id": "801|Test.esp", "type": "NPC_ FULL", "string": "过期译文", "original": "Old"},
        ])
    )
    request = MainLibraryImportRequest(
        source_path=str(plugin), translation_path=str(pair), main_name="Test", create_new=True, base_dir=tmp_path
    )
    result = import_main_library_from_file(request, RequestContext("test"))
    assert result.imported_count == 1
    assert list(DictionaryLibrary(tmp_path).library_entries(library_name="Test")) == [("Hello", "你好", "Test", "Test")]


def test_import_rejects_zero_eligible_entries_without_creating_main(tmp_path):
    untranslated = tmp_path / "empty.json"
    untranslated.write_text(
        json.dumps([
            {"key": "k1", "original": "One", "translation": "", "stage": 0},
            {"key": "k2", "original": "Two", "translation": "二？", "stage": 2},
        ]),
        encoding="utf-8",
    )
    db_dir = tmp_path / "db"
    with pytest.raises(ValueError, match="不包含可入库的双语译文词条"):
        import_main_library_from_file(
            MainLibraryImportRequest(
                source_path=str(untranslated),
                main_name="EmptyLib",
                create_new=True,
                base_dir=db_dir,
                format_hint="json.paratranz",
            ),
            RequestContext("test"),
        )
    assert DictionaryLibrary(db_dir).list_mains() == []


def test_append_import_fails_without_recreating_main_deleted_during_parse(tmp_path, monkeypatch):
    _target, xml_path = target_and_source(tmp_path, "xml.eet")
    db_dir = tmp_path / "db"
    lib = DictionaryLibrary(db_dir)
    lib.save([], "Init", main="Target", create_main=True)

    real_prepare = dictionary_main_import.prepare_open_file

    def prepare_then_delete(*args, **kwargs):
        prepared = real_prepare(*args, **kwargs)
        assert DictionaryLibrary(db_dir).delete_main("Target")
        return prepared

    monkeypatch.setattr(dictionary_main_import, "prepare_open_file", prepare_then_delete)
    with pytest.raises(ValueError, match="找不到主库：Target"):
        import_main_library_from_file(
            MainLibraryImportRequest(
                source_path=str(xml_path),
                main_name="Target",
                create_new=False,
                base_dir=db_dir,
            ),
            RequestContext("test"),
        )
    assert lib.list_mains() == []


def test_paired_translation_import_respects_mid_parse_cancellation(tmp_path, monkeypatch):
    (tmp_path / "orig").mkdir()
    (tmp_path / "cn").mkdir()
    original_esp = write_plugin(tmp_path / "orig" / "Quest.esp", [(0x800, "Sword", "Iron Sword")])
    translated_esp = write_plugin(tmp_path / "cn" / "Quest.esp", [(0x800, "Sword", "铁剑")])
    db_dir = tmp_path / "db"
    cancel = threading.Event()

    from transbridge.application.io import migration_import

    real_map = migration_import._map_to_target

    def cancel_inside_map(*args, **kwargs):
        cancel.set()
        return real_map(*args, **kwargs)

    monkeypatch.setattr(migration_import, "_map_to_target", cancel_inside_map)
    with pytest.raises(ValueError, match="取消"):
        import_main_library_from_file(
            MainLibraryImportRequest(
                source_path=str(original_esp),
                translation_path=str(translated_esp),
                main_name="CancelledLib",
                create_new=True,
                base_dir=db_dir,
            ),
            RequestContext("test"),
            cancellation=cancel,
        )
    assert DictionaryLibrary(db_dir).list_mains() == []


def test_import_with_activate_rolls_back_atomically_when_cancelled_before_commit(tmp_path, monkeypatch):
    _target, xml_path = target_and_source(tmp_path, "xml.eet")
    db_dir = tmp_path / "db"
    cancel = threading.Event()
    real_save = DictionaryLibrary.save
    calls = 0

    def cancel_on_commit_checkpoint(self, *args, checkpoint=None, **kwargs):
        def wrapped_checkpoint():
            nonlocal calls
            calls += 1
            # Trigger cancellation right before publish/commit while write transaction is active.
            if calls >= 4:
                cancel.set()
            if checkpoint is not None:
                checkpoint()

        return real_save(self, *args, checkpoint=wrapped_checkpoint, **kwargs)

    monkeypatch.setattr(DictionaryLibrary, "save", cancel_on_commit_checkpoint)
    with pytest.raises(ValueError, match="取消"):
        import_main_library_from_file(
            MainLibraryImportRequest(
                source_path=str(xml_path),
                main_name="AtomicLib",
                create_new=True,
                base_dir=db_dir,
                activate=True,
            ),
            RequestContext("test"),
            cancellation=cancel,
        )
    lib = DictionaryLibrary(db_dir)
    assert lib.list_mains() == []
    assert lib.active_main() == ""
    assert list(lib.library_entries()) == []
