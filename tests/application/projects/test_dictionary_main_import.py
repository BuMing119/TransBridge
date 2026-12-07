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
