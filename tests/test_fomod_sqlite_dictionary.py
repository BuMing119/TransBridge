from __future__ import annotations

from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
import sqlite3
import zipfile

import pytest

from tests.plugin_fixtures import write_plugin
from transbridge.application.capabilities import CapabilityRegistry
from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.application.fomod import FomodTaskDraft
from transbridge.application.io import EntryKey, SourceNamespace
from transbridge.application.tasks import (
    TASKS_MANAGE_PERMISSION,
    JobState,
    OwnerRef,
    TaskRuntime,
)
from transbridge.bootstrap.runtime import AppRuntime, RuntimePorts, UseCaseRegistry
from transbridge.config.repository import ConfigRepository
from transbridge.config.text_encoding import TextEncodingDefaults, TextEncodings
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.fomod.pipeline import FomodPipeline
from transbridge.parser.plugin_parser import PluginParser
from transbridge.translation_memory import TranslationMemoryManager
from transbridge.translation_memory.library import DictionaryLibrary, DictionaryLibraryError
from transbridge.translation_memory.library_tm_adapter import LibraryTranslationMemoryService
from transbridge.ui.operations.production import build_operation_plan_facade


def _fomod_zip(zip_path: Path, plugin_name: str, records: list[tuple[int, str, str]], tmp_dir: Path) -> Path:
    esp = write_plugin(tmp_dir / plugin_name, records)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("fomod/ModuleConfig.xml", "<config/>")
        archive.write(esp, arcname=plugin_name)
    return esp


def _save_plugin_records(
    library: DictionaryLibrary,
    esp_path: Path,
    translations: list[str],
    *,
    main: str = "",
) -> list[TranslationEntry]:
    entries = PluginParser().parse_plugin(esp_path)
    saved = [replace(entry, translation=text, stage=1) for entry, text in zip(entries, translations, strict=True)]
    library.save(saved, esp_path.stem, main=main, create_main=bool(main and main not in library.list_mains()))
    return saved


def test_fomod_uses_sqlite_v4_exact_match_personal_over_main_and_skips_pure_text(tmp_path):
    dict_dir = tmp_path / "custom_tm"
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    esp = _fomod_zip(
        tmp_path / "mod.zip",
        "Sample.esp",
        [
            (0x800, "SwordEdid", "Iron Sword"),
            (0x801, "ShieldEdid", "Iron Shield"),
            (0x802, "HelmEdid", "Iron Helm"),
            (0x803, "BootsEdid", "Iron Boots"),
        ],
        src_dir,
    )
    entries = PluginParser().parse_plugin(esp)
    library = DictionaryLibrary(dict_dir)
    # 0x800 in both personal and active main -> personal must win.
    # 0x801 only in active main -> active main hits.
    # 0x802 only in unselected main -> ignored.
    # 0x803 text-only match from another plugin -> ignored (Option B exact-record only).
    library.save([replace(entries[0], translation="个人铁剑", stage=1)], "Sample")
    library.save(
        [
            replace(entries[0], translation="主库铁剑", stage=1),
            replace(entries[1], translation="主库铁盾", stage=1),
        ],
        "Sample",
        main="University",
        create_main=True,
    )
    library.save([replace(entries[2], translation="未激活铁盔", stage=1)], "Sample", main="Unused", create_main=True)
    library.save(
        [
            TranslationEntry(
                "other_k",
                "other_k",
                "Iron Boots",
                "跨插件文本铁靴",
                1,
                "NPC_:FULL",
            )
        ],
        "OtherPlugin",
    )
    library.select_main("University")

    result = FomodPipeline(dictionary_base_dir=dict_dir).run(
        str(tmp_path / "mod.zip"),
        str(tmp_path / "out.zip"),
        work_dir=str(tmp_path / "work"),
        target_lang="zh_CN",
        ai_enabled=False,
    )
    assert result.dict_applied == 2
    assert result.unresolved == 2
    assert result.provenance_sources == {
        "dictionary:personal": 1,
        "dictionary:main:University": 1,
    }


def test_fomod_uses_one_dictionary_snapshot_for_all_plugins(tmp_path, monkeypatch):
    library = DictionaryLibrary(tmp_path / "tm")
    with zipfile.ZipFile(tmp_path / "mod.zip", "w") as archive:
        archive.writestr("fomod/ModuleConfig.xml", "<config/>")
        for name in ("First", "Second"):
            esp = write_plugin(tmp_path / f"{name}.esp", [(0x800, "Greeting", "Hello")])
            archive.write(esp, arcname=esp.name)
            for main in ("A", "B"):
                _save_plugin_records(library, esp, [f"{main}-{name}"], main=main)
    library.select_main("A")
    read = DictionaryLibrary.active_records
    snapshots = []

    def switch_after_read(current):
        snapshot = read(current)
        snapshots.append(snapshot[2])
        library.select_main("B")
        return snapshot

    monkeypatch.setattr(DictionaryLibrary, "active_records", switch_after_read)
    pipeline = FomodPipeline(dictionary_base_dir=tmp_path / "tm")
    for main in ("A", "B"):
        result = pipeline.run(
            str(tmp_path / "mod.zip"),
            str(tmp_path / f"{main}.zip"),
            work_dir=str(tmp_path / f"work-{main}"),
            target_lang="zh_CN",
            ai_enabled=False,
        )
        assert result.provenance_sources == {f"dictionary:main:{main}": 2}
        with zipfile.ZipFile(tmp_path / f"{main}.zip") as archive:
            for name in ("First", "Second"):
                output = tmp_path / f"{name}.esp"
                output.write_bytes(archive.read(output.name))
                assert PluginParser().parse_plugin(output)[0].original == f"{main}-{name}"
    assert snapshots == ["A", "B"]


def test_fomod_skips_record_when_original_text_changed(tmp_path):
    dict_dir = tmp_path / "tm"
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    esp = _fomod_zip(tmp_path / "mod.zip", "Sample.esp", [(0x800, "SwordEdid", "Steel Sword")], src_dir)
    entry = PluginParser().parse_plugin(esp)[0]
    DictionaryLibrary(dict_dir).save(
        [replace(entry, original="Old Iron Sword", translation="旧铁剑", stage=1)],
        "Sample",
    )

    result = FomodPipeline(dictionary_base_dir=dict_dir).run(
        str(tmp_path / "mod.zip"),
        str(tmp_path / "out.zip"),
        work_dir=str(tmp_path / "work"),
        target_lang="zh_CN",
        ai_enabled=False,
    )
    assert result.dict_applied == 0
    assert result.unresolved == 1


@pytest.mark.parametrize("legacy_version", [1, 2, 3])
def test_fomod_rejects_legacy_sqlite_schema_explicitly(tmp_path, legacy_version):
    dict_dir = tmp_path / "tm"
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    esp = _fomod_zip(tmp_path / "mod.zip", "Sample.esp", [(0x800, "SwordEdid", "Iron Sword")], src_dir)
    _save_plugin_records(DictionaryLibrary(dict_dir), esp, ["铁剑"])
    with closing(sqlite3.connect(dict_dir / "libraries.sqlite3")) as db, db:
        db.execute(f"PRAGMA user_version = {legacy_version}")

    entry = PluginParser().parse_plugin(esp)[0]
    library = DictionaryLibrary(dict_dir)
    with pytest.raises(DictionaryLibraryError, match="不支持的词典文件"):
        LibraryTranslationMemoryService(
            library,
            entries_by_key={entry.identity: entry},
            mod_file_id=esp.stem,
        )

    pipeline = FomodPipeline(dictionary_base_dir=dict_dir)
    with pytest.raises(RuntimeError, match="FOMOD_PIPELINE_FAILED"):
        pipeline.run(
            str(tmp_path / "mod.zip"),
            str(tmp_path / "out.zip"),
            work_dir=str(tmp_path / "work"),
            target_lang="zh_CN",
            ai_enabled=False,
        )
    assert pipeline.last_report is not None
    assert any("不支持的词典文件" in diag.message for diag in pipeline.last_report.diagnostics)


def test_formal_desktop_operation_plan_facade_passes_configured_dictionary_root(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "transbridge.translation_memory.library.default_library_dir",
        lambda: tmp_path / "wrong_default",
    )
    configured_root = tmp_path / "configured_dictionary_root"
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    esp = _fomod_zip(tmp_path / "mod.zip", "DesktopMod.esp", [(0x800, "Greeting", "Hello")], src_dir)
    _save_plugin_records(DictionaryLibrary(configured_root), esp, ["你好桌面词典"])

    defaults = TextEncodingDefaults(ConfigRepository(tmp_path / "cfg.ini", legacy_path=tmp_path / "legacy-cfg"))
    defaults.save(TextEncodings())

    class _NoopPort:
        pass

    class _InlineBackend:
        def start(self, run_id, target):
            del run_id
            target()

        def cancel_hint(self, run_id):
            del run_id

        def join(self, run_id, timeout=None):
            del run_id, timeout
            return True

        def close(self, timeout=None):
            del timeout
            return True

    class _Ids:
        def __init__(self) -> None:
            self.n = 0

        def new_id(self) -> str:
            self.n += 1
            return f"run-{self.n}"

    class _Clock:
        def __init__(self) -> None:
            self.value = datetime(2026, 12, 7, tzinfo=UTC)

        def now(self) -> datetime:
            self.value += timedelta(seconds=1)
            return self.value

    tasks = TaskRuntime(id_generator=_Ids(), clock=_Clock(), backend=_InlineBackend())
    runtime = AppRuntime(
        settings={"translation_memory_root": str(configured_root)},
        capabilities=CapabilityRegistry(),
        ports=RuntimePorts(_NoopPort(), _NoopPort(), _NoopPort(), _NoopPort()),
        use_cases=UseCaseRegistry({"text_encoding_defaults": defaults}),
        tasks=tasks,
    )
    owner = OwnerRef("desktop", "test", permissions=frozenset({TASKS_MANAGE_PERMISSION}))
    ctx = RequestContext(owner.owner_id, permissions=owner.permissions)
    facade = build_operation_plan_facade(runtime, ctx)

    from transbridge.fileops import FilterRules
    from transbridge.ui.operations.plan_view import OperationKind

    feature = facade._features[OperationKind.FOMOD]
    draft = feature.create_draft(
        ctx,
        False,
        {
            "draft": FomodTaskDraft(
                str(tmp_path / "mod.zip"),
                str(tmp_path / "out.zip"),
                "zh_CN",
                "cfg-hash",
                ai_enabled=False,
            ),
            "rules": FilterRules.from_preset("默认（全部保留）"),
        },
    )
    checks = feature.mapper.preflight(draft)
    job_ref = feature.submit(draft, checks, owner, tasks)
    try:
        snapshot = tasks.get(job_ref, owner)
        assert snapshot.state is JobState.COMPLETED
        report = facade.read_task_result(job_ref, owner)
        assert report is not None and report.outcome is OperationOutcome.COMPLETED
        assert report.artifact_refs == (str(tmp_path / "out.zip"),)
        extract_dir = tmp_path / "verify_out"
        with zipfile.ZipFile(tmp_path / "out.zip") as archive:
            archive.extractall(extract_dir)
        out_entries = PluginParser().parse_plugin(extract_dir / "DesktopMod.esp")
        assert [item.original for item in out_entries] == ["你好桌面词典"]
    finally:
        tasks.close()
        runtime.close()


def test_fomod_explicit_tm_manager_injection_remains_supported(tmp_path):
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    esp = _fomod_zip(tmp_path / "mod.zip", "Explicit.esp", [(0x800, "Greeting", "Hello")], src_dir)
    entry = PluginParser().parse_plugin(esp)[0]
    tm = TranslationMemoryManager()
    key = EntryKey(SourceNamespace("source:plugin:unrelated"), entry.key, entry.original)
    tm.add(
        "",
        "Hello",
        "内存词典译文",
        mod_file_id="Explicit",
        source_locale="en_US",
        target_locale="zh_CN",
        stage=1,
        source_namespace=key.namespace.value,
        source_fingerprint="other",
    )

    result = FomodPipeline(tm_manager=tm).run(
        str(tmp_path / "mod.zip"),
        str(tmp_path / "out.zip"),
        work_dir=str(tmp_path / "work"),
        target_lang="zh_CN",
        ai_enabled=False,
    )
    assert result.dict_applied == 1
