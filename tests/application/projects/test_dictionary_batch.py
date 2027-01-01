"""MEMO-001: exercise scanning, plugin attachment, and independent personal commits."""

from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

from tests.plugin_fixtures import write_plugin
from transbridge.application.projects.dictionary_batch import BatchPair, BatchTarget, run_batch, scan_inputs
from transbridge.application.tasks.controls import CancellationToken, TaskCancelled
from transbridge.config.text_encoding import TextEncodings
from transbridge.parser.plugin_parser import PluginParser
from transbridge.translation_memory.library import DictionaryLibrary


def _context(tmp_path):
    return SimpleNamespace(
        game_profile="skyrim_se",
        dictionary_base_dir=tmp_path / "libraries",
        text_encoding_defaults=SimpleNamespace(load=lambda: TextEncodings()),
    )


def _xml(path: Path, text: str, *, original: str = "Hello") -> Path:
    path.write_text(
        "<SSTXMLRessources><Params><Addon>Greeting.esp</Addon></Params><Content>"
        "<String List='0'><EDID>Speaker</EDID><REC>NPC_:FULL</REC>"
        f"<Source>{original}</Source><Dest>{text}</Dest></String></Content></SSTXMLRessources>",
        encoding="utf-8",
    )
    return path


def test_scan_and_import_mixed_inputs_preserves_plugin_identity_and_scope(tmp_path):
    context = _context(tmp_path)
    target = BatchTarget.from_context(context)
    context.dictionary_base_dir = tmp_path / "unrelated"
    originals = tmp_path / "originals"
    originals.mkdir()
    translations = tmp_path / "translations"
    translations.mkdir()
    subdir = translations / "subdir"
    subdir.mkdir()
    plugin = write_plugin(originals / "Greeting.esp", [(0x800, "Speaker", "Hello"), (0x801, "Extra", "Extra")])
    other = write_plugin(originals / "Second.esm", [(0x800, "Speaker", "Hello")])
    original_bytes = plugin.read_bytes()
    first = _xml(translations / "renamed.xml", "你好")
    second = write_plugin(subdir / "Second.esm", [(0x800, "Speaker", "您好")])
    (translations / "ignored.txt").write_text("extra")
    token = CancellationToken()
    scan = scan_inputs((originals, plugin), (first, translations, second), cancellation=token)
    assert scan.plugins == (plugin, other)
    assert not scan.issues
    assert [(pair.plugin, pair.translation) for pair in scan.pairs] == [(plugin, first), (other, second)]
    assert not target.library.base_dir.exists()
    assert (target.game, target.source_locale, target.target_locale) == ("skyrimse", "en", "zh")

    seen = []
    results = run_batch(target, scan.pairs, cancellation=token, progress=lambda *args: seen.append(args))
    assert seen == [(1, 2, first), (2, 2, second)]
    assert [(r.status, r.total, r.matched, r.inserted) for r in results] == [
        ("success", 2, 1, 1),
        ("success", 1, 1, 1),
    ]
    library = DictionaryLibrary(tmp_path / "libraries")
    assert library.list_mains() == []
    assert not context.dictionary_base_dir.exists()
    assert plugin.read_bytes() == original_bytes
    assert sorted((r.source_mod, r.translation) for r in library.active_records()[0]) == [
        ("Greeting", "你好"),
        ("Second", "您好"),
    ]
    entry = next(iter(PluginParser().parse_plugin(plugin)))
    assert library.matcher().lookup(entry, "Greeting") == ("你好", "key")
    repeated = run_batch(target, scan.pairs, cancellation=token)
    assert all(r.unchanged == 1 and not r.changed for r in repeated)


def test_later_translation_protected_unless_overwrite_and_main_never_touched(tmp_path):
    target = BatchTarget.from_context(_context(tmp_path))
    plugin = write_plugin(tmp_path / "Greeting.esp", [(0x800, "Speaker", "Hello")])
    first = BatchPair(_xml(tmp_path / "one.xml", "你好"), plugin)
    second = BatchPair(_xml(tmp_path / "two.xml", "您好"), plugin)
    target.library.save([], "Base", main="Reference", create_main=True, activate_main=True)
    token = CancellationToken()
    one, two = run_batch(target, (first, second), cancellation=token)
    assert one.inserted == two.protected == 1
    assert target.library.active_records()[0][0].translation == "你好"
    (updated,) = run_batch(target, (second,), overwrite=True, cancellation=token)
    assert updated.updated == 1
    personal, main, name = target.library.active_records()
    assert (personal[0].translation, main, name) == ("您好", [], "Reference")


def test_independent_failure_unmatched_and_cancel_keep_prior_commits(tmp_path):
    target = BatchTarget.from_context(_context(tmp_path))
    plugin = write_plugin(tmp_path / "Greeting.esp", [(0x800, "Speaker", "Hello")])
    first = BatchPair(_xml(tmp_path / "one.xml", "你好"), plugin)
    stale = BatchPair(_xml(tmp_path / "old.xml", "旧译", original="Different"), plugin)
    broken = replace(first, translation=tmp_path / "missing.xml")
    second = BatchPair(_xml(tmp_path / "two.xml", "您好"), plugin)
    event = Event()

    def cancel(index, _total, _path):
        if index == 4:
            event.set()

    pairs = (broken, stale, first, second, replace(first, plugin=None))
    results = run_batch(target, pairs, cancellation=CancellationToken(event), progress=cancel, overwrite=True)
    assert [r.status for r in results] == ["failed", "skipped", "success", "cancelled", "pending"]
    assert results[0].note and results[1].total == 1 and results[1].matched == 0
    assert target.library.active_records()[0][0].translation == "你好"


def test_invalid_inputs_stay_visible_and_scan_cancellation_is_propagated(tmp_path):
    bad = tmp_path / "bad.xml"
    bad.write_text("<not-xml")
    missing = tmp_path / "absent.esp"
    scan = scan_inputs((missing,), (bad,), cancellation=CancellationToken())
    assert scan.issues and not scan.plugins
    assert scan.pairs[0].blocked and scan.pairs[0].note
    event = Event()
    event.set()
    with pytest.raises(TaskCancelled):
        scan_inputs((tmp_path,), (bad,), cancellation=CancellationToken(event))


def test_invalid_xml_details_stay_in_logs_and_out_of_row_messages(tmp_path, caplog):
    plugin = write_plugin(tmp_path / "Greeting.esp", [(0x800, "Speaker", "Hello")])
    xml = tmp_path / "bad.xml"
    xml.write_text("<DocumentElement><ESP><ID>invalid</ID></ESP></DocumentElement>")
    (result,) = run_batch(
        BatchTarget.from_context(_context(tmp_path)), (BatchPair(xml, plugin),), cancellation=CancellationToken()
    )
    assert result.status == "failed"
    assert result.note == "无法读取译文，请检查文件格式和内容是否完整。"
    assert "IMPORT_XML_INVALID" in caplog.text
